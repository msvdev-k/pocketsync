import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True, slots=True, eq=False, match_args=False)
class GitError:
    """Описание ошибки при выполнении операции Git.

    Attributes:
        code: Код возврата процесса или внутренний код ошибки
        reason: Описание причины сбоя
    """
    code: int
    reason: str


@dataclass(frozen=True, slots=True, eq=False, match_args=False)
class BundleCreateResult:
    """Результат создания пакета изменений (.bundle).

    Attributes:
        bundle_path: Полный путь к созданному .bundle файлу
        is_full: True, если упакована вся история репозитория; False, если только инкрементальный диапазон
        tags_included: Список имён всех тегов, включённых в пакет
    """
    bundle_path: Path
    is_full: bool
    tags_included: list[str]


@dataclass(frozen=True, slots=True, eq=False, match_args=False)
class BundleApplyResult:
    """Отчёт о применении пакета изменений (.bundle) к репозиторию.

    Attributes:
        bundle_path: Путь к применённому .bundle файлу
        branch_updated: True, если целевая ветка продвинулась вперёд; False, если изменений не было
        updated_tags: Список существующих тегов, которые сдвинулись на более новые фиксированные положения
        created_tags: Список новых тегов, добавленных из пакета
        skipped_tags: Список тегов из пакета, которые не требовали обновления (актуальные или устаревшие)
    """
    bundle_path: Path
    branch_updated: bool
    updated_tags: list[str]
    created_tags: list[str]
    skipped_tags: list[str]


@dataclass(frozen=True, slots=True, eq=False, match_args=False)
class TagInfo:
    """Информация о теге в репозитории.

    Attributes:
        name: Имя тега (идентификатор синхронизируемого каталога)
        commit_hash: Полный SHA-1 хэш фиксированного изменения, на который указывает тег
        timestamp: UNIX-время фиксации изменений (в секундах)
    """
    name: str
    commit_hash: str
    timestamp: int


def timestamp_to_str(ts: int) -> str:
    """Форматирует UNIX-время в локальное или UTC представление для имени файла."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone()
    return dt.strftime("%Y%m%d_%H%M%S")


class GitRepository:
    """Обёртка над Git-репозиторием для синхронизации через пакеты (.bundle).

    Attributes:
        repo_path: Путь к рабочему каталогу Git-репозитория
        bundle_dir: Путь к каталогу на внешнем носителе для хранения пакетов
        repository_tag: Уникальный тег текущего экземпляра репозитория
        target_branch: Имя синхронизируемой ветки (по умолчанию 'master')
    """

    def __init__(self,
                 repo_path: Path,
                 bundle_dir: Path,
                 repository_tag: str,
                 target_branch: str = "master") -> None:
        self.repo_path: Path = repo_path
        self.bundle_dir: Path = bundle_dir
        self.repository_tag: str = repository_tag
        self.target_branch: str = target_branch

    def _run_git(self, *args: str) -> tuple[int, str, str]:
        """Выполняет терминальную команду git с переданными аргументами в каталоге репозитория.

        Args:
            *args: Аргументы командной строки для исполняемого файла git.

        Returns:
            Кортеж (код_возврата, стандартный_вывод, вывод_ошибок).
        """
        cmd = ("git", *args)
        try:
            proc = subprocess.run(
                cmd,
                cwd=self.repo_path,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
        except FileNotFoundError:
            return 127, "", "Исполняемый файл 'git' не найден в системе (PATH)."
        except OSError as e:
            return 1, "", f"Ошибка запуска процесса git: {e}"

    def resolve_commit_hash(self, commit_ref: str) -> str | None:
        """Преобразует символьную ссылку (ветку, тег, ревизию) в полный SHA-1 хэш фиксированного изменения.

        Args:
            commit_ref: Имя ветки, тега, хэш или выражение ревизии (например, 'HEAD~1').

        Returns:
            Строка с полным хэшем фиксированного изменения или None, если ссылка не найдена.
        """
        code, out, _ = self._run_git(
            "rev-parse", "--verify", "--quiet", "--end-of-options", f"{commit_ref}^{{commit}}"
        )
        return out if code == 0 and out else None

    def get_commit_timestamp(self, commit_ref: str) -> int | None:
        """Возвращает время создания фиксации изменений в формате UNIX timestamp (в секундах).

        Args:
            commit_ref: Ссылка на фиксацию изменений или её хэш.

        Returns:
            Целое число секунд с начала эпохи UNIX или None при ошибке.
        """
        code, out, _ = self._run_git("show", "-s", "--format=%ct", "--end-of-options", commit_ref)
        if code == 0 and out.isdigit():
            return int(out)
        return None

    def get_all_tags(self) -> list[TagInfo] | GitError:
        """Возвращает список всех локальных тегов, отсортированных по дате фиксации изменений.

        Поддерживает как легковесные, так и аннотированные теги.

        Returns:
            Список объектов TagInfo (от старых к новым) либо GitError при сбое.
        """
        code, out, err = self._run_git(
            "for-each-ref",
            "--format=%(refname:short)|%(objectname)|%(*objectname)|%(committerdate:unix)|%(*committerdate:unix)",
            "refs/tags"
        )
        if code != 0:
            return GitError(code=code, reason=f"Не удалось получить список тегов: {err}")

        if not out:
            return []

        tags: list[TagInfo] = []
        for line in out.splitlines():
            parts = line.split("|")
            if len(parts) != 5:
                continue
            name, obj_hash, commit_hash, obj_ts, commit_ts = parts
            # Для аннотированных тегов берем (*objectname), для легковесных — objectname
            commit_hash = commit_hash or obj_hash
            commit_timestamp = int(commit_ts or obj_ts)
            tags.append(TagInfo(name=name, commit_hash=commit_hash, timestamp=commit_timestamp))

        tags.sort(key=lambda t: t.timestamp)
        return tags

    def is_ancestor(self, older_commit: str, newer_commit: str) -> bool:
        """Проверяет, является ли older_commit предком newer_commit в графе истории.

        Args:
            older_commit: Хэш или ссылка предполагаемого родительской точки фиксации изменений.
            newer_commit: Хэш или ссылка предполагаемого дочерней точки фиксации изменений.

        Returns:
            True, если older_commit достижим из newer_commit (включая их совпадение).
        """
        code, _, _ = self._run_git(
            "merge-base", "--is-ancestor", "--end-of-options", older_commit, newer_commit
        )
        return code == 0

    def ensure_clean_branch(self) -> GitError | None:
        """Проверяет готовность репозитория к синхронизации.

        Убеждается, что активна целевая ветка (target_branch) и в рабочем каталоге
        отсутствуют незафиксированные или неотслеживаемые изменения.

        Returns:
            None, если репозиторий готов к работе, иначе GitError с описанием проблемы.
        """
        code, current_branch, err = self._run_git("rev-parse", "--abbrev-ref", "HEAD")
        if code != 0:
            return GitError(code=code, reason=f"Не удалось определить текущую ветку: {err}")

        if current_branch != self.target_branch:
            err = f"Текущая ветка '{current_branch}', а для синхронизации требуется '{self.target_branch}'."
            return GitError(code=1, reason=err)

        code, status_out, err = self._run_git("status", "--porcelain")
        if code != 0:
            return GitError(code=code, reason=f"Ошибка проверки статуса репозитория: {err}")

        if status_out:
            err = "В рабочем каталоге есть незафиксированные изменения.\nЗафиксируйте их перед синхронизацией."
            return GitError(code=1, reason=err)

        return None

    def verify_bundle(self, bundle_path: Path) -> GitError | None:
        """Проверяет существование, целостность и применимость файла пакета (.bundle).

        Args:
            bundle_path: Путь к проверяемому .bundle файлу.

        Returns:
            None, если пакет валиден и может быть применён, иначе GitError.
        """
        if not bundle_path.is_file():
            return GitError(code=1, reason=f"Файл пакета не найден:\n  {bundle_path}")

        code, _, err = self._run_git("bundle", "verify", str(bundle_path))
        if code != 0:
            err = f"Проверка пакета не пройдена (возможно, он повреждён или не хватает фиксированных изменений):\n{err}"
            return GitError(code=code, reason=err)

        return None

    def create_bundle(self, full: bool = False) -> BundleCreateResult | GitError:
        """Фиксирует текущее состояние тегом и упаковывает изменения в .bundle файл.

        Предварительно сдвигает тег текущей машины (repository_tag) на последний коммит
        целевой ветки. При full=False упаковывает диапазон от родителя самого раннего тега
        до конца ветки (включая все теги); при full=True — всю историю ветки.

        Args:
            full: Если True, принудительно создаёт полный пакет всей истории.

        Returns:
            BundleCreateResult с путём к созданному файлу и списком тегов или GitError.
        """
        branch_err = self.ensure_clean_branch()
        if branch_err is not None:
            return branch_err

        head_hash = self.resolve_commit_hash(self.target_branch)
        if not head_hash:
            return GitError(code=1, reason=f"Ветка '{self.target_branch}' не содержит коммитов.")

        head_ts = self.get_commit_timestamp(head_hash)
        if head_ts is None:
            return GitError(code=1, reason="Не удалось получить дату последней фиксации изменений.")

        # 1. Сдвигаем тег текущей машины на последний коммит master
        code, _, err = self._run_git(
            "tag", "-f", "--end-of-options", self.repository_tag, head_hash
        )
        if code != 0:
            return GitError(code=code, reason=f"Не удалось обновить тег '{self.repository_tag}':\n  {err}")

        tags_res = self.get_all_tags()
        if isinstance(tags_res, GitError):
            return tags_res

        tag_names = [t.name for t in tags_res]

        # 2. Определяем начальную дату и ревизии для упаковки
        if full or not tags_res:
            # Полный бандл: берем самый первый коммит в истории для формирования имени файла
            code, roots, _ = self._run_git(
                "rev-list", "--max-parents=0", "--reverse", "--end-of-options", self.target_branch
            )
            first_root = roots.splitlines()[0] if code == 0 and roots else head_hash
            start_ts = self.get_commit_timestamp(first_root) or head_ts
            rev_args = (self.target_branch, "--tags")
            is_full_bundle = True

        else:
            # Инкрементальный бандл от самого раннего тега
            oldest_tag = tags_res[0]
            base_commit = oldest_tag.commit_hash

            # Чтобы сам base_commit (и самый младший тег) попал внутрь бандла, берем его родителя
            parent_of_base = self.resolve_commit_hash(f"{base_commit}^1")

            if parent_of_base is not None:
                start_ts = self.get_commit_timestamp(parent_of_base) or oldest_tag.timestamp
                rev_args = (f"{parent_of_base}..{self.target_branch}", "--tags")
                is_full_bundle = False

            else:
                code, roots, _ = self._run_git(
                    "rev-list", "--max-parents=0", "--reverse", "--end-of-options", self.target_branch
                )
                first_root = roots.splitlines()[0] if code == 0 and roots else head_hash
                start_ts = self.get_commit_timestamp(first_root) or head_ts
                rev_args = (self.target_branch, "--tags")
                is_full_bundle = True

        # 3. Формируем имя файла с диапазоном дат
        try:
            self.bundle_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return GitError(code=1, reason=f"Не удалось создать или открыть каталог с пакетами: {e}")

        filename = f"{timestamp_to_str(start_ts)}_to_{timestamp_to_str(head_ts)}.bundle"
        bundle_path = self.bundle_dir / filename

        # 4. Создаем бандл
        code, _, err = self._run_git("bundle", "create", str(bundle_path), *rev_args)
        if code != 0:
            return GitError(code=code, reason=f"Ошибка при создании bundle-файла:\n{err}")

        return BundleCreateResult(
            bundle_path=bundle_path,
            is_full=is_full_bundle,
            tags_included=tag_names,
        )

    def cleanup_temp_refs(self) -> None:
        """Удаляет временные ссылки из пространства имён refs/pocketsync/* после импорта."""
        code, out, _ = self._run_git("for-each-ref", "--format=%(refname)", "refs/pocketsync")
        if code == 0 and out:
            for ref in out.splitlines():
                self._run_git("update-ref", "-d", "--end-of-options", ref)

    def apply_bundle(self, bundle_path: Path) -> BundleApplyResult | GitError:
        """Проверяет пакет, обновляет целевую ветку (fast-forward) и теги строго вперёд.

        Загружает объекты во временную область refs/pocketsync/*, проверяет отсутствие
        расхождения истории, обновляет ветку и сдвигает теги только на более новые положения.

        Args:
            bundle_path: Путь к применяемому .bundle файлу.

        Returns:
            BundleApplyResult со сводкой обновлённых и добавленных ссылок или GitError.
        """

        branch_err = self.ensure_clean_branch()
        if branch_err is not None:
            return branch_err

        verify_err = self.verify_bundle(bundle_path)
        if verify_err is not None:
            return verify_err

        old_head = self.resolve_commit_hash(self.target_branch)
        if not old_head:
            return GitError(code=1, reason=f"Ветка '{self.target_branch}' не найдена.")

        self.cleanup_temp_refs()
        try:
            # 1. Загружаем все ссылки из бандла во временное пространство refs/pocketsync/*
            code, _, err = self._run_git(
                "fetch", "--no-tags", str(bundle_path),
                f"refs/heads/{self.target_branch}:refs/pocketsync/heads/{self.target_branch}",
                "refs/tags/*:refs/pocketsync/tags/*"
            )
            if code != 0:
                return GitError(code=code, reason=f"Ошибка при чтении объектов из пакета:\n{err}")

            # 2. Обновляем ветку master (строго fast-forward)
            bundle_branch_hash = self.resolve_commit_hash(f"refs/pocketsync/heads/{self.target_branch}")
            branch_updated = False

            if bundle_branch_hash and bundle_branch_hash != old_head:
                if self.is_ancestor(old_head, bundle_branch_hash):
                    code, _, err = self._run_git(
                        "merge", "--ff-only", "--end-of-options", bundle_branch_hash
                    )
                    if code != 0:
                        err = f"Не удалось выполнить fast-forward ветки {self.target_branch}:\n{err}"
                        return GitError(code=code, reason=err)
                    branch_updated = True

                elif not self.is_ancestor(bundle_branch_hash, old_head):
                    err = (
                        f"Обнаружено расхождение истории в ветке '{self.target_branch}'.\n"
                        "Автоматическое слияние отменено для защиты истории."
                    )
                    return GitError(code=1, reason=err)

            new_head = self.resolve_commit_hash(self.target_branch) or old_head

            # 3. Обновляем теги строго вперед (если новый коммит является потомком старого)
            updated_tags: list[str] = []
            created_tags: list[str] = []
            skipped_tags: list[str] = []
            code, temp_tags_out, _ = self._run_git(
                "for-each-ref",
                "--format=%(refname:strip=3)|%(objectname)|%(*objectname)",
                "refs/pocketsync/tags"
            )
            if code == 0 and temp_tags_out:
                for line in temp_tags_out.splitlines():
                    parts = line.split("|")
                    if len(parts) != 3:
                        continue
                    tag_name, obj_hash, deref_hash = parts
                    bundle_tag_commit = deref_hash or obj_hash

                    local_tag_commit = self.resolve_commit_hash(f"refs/tags/{tag_name}")
                    if local_tag_commit is None:
                        t_code, _, _ = self._run_git(
                            "tag", "--end-of-options", tag_name, bundle_tag_commit
                        )
                        if t_code == 0:
                            created_tags.append(tag_name)
                    elif local_tag_commit == bundle_tag_commit:
                        skipped_tags.append(tag_name)
                    elif self.is_ancestor(local_tag_commit, bundle_tag_commit):
                        t_code, _, _ = self._run_git(
                            "tag", "-f", "--end-of-options", tag_name, bundle_tag_commit
                        )
                        if t_code == 0:
                            updated_tags.append(tag_name)
                    else:
                        # Тег в бандле старее локального или на другой ветке — пропускаем
                        skipped_tags.append(tag_name)

            # 4. Если ветка master продвинулась вперед — обновляем тег текущей машины
            if branch_updated:
                t_code, _, _ = self._run_git("tag", "-f", "--end-of-options", self.repository_tag, new_head)
                if t_code == 0:
                    if self.repository_tag not in updated_tags and self.repository_tag not in created_tags:
                        updated_tags.append(self.repository_tag)
                    if self.repository_tag in skipped_tags:
                        skipped_tags.remove(self.repository_tag)

            return BundleApplyResult(
                bundle_path=bundle_path,
                branch_updated=branch_updated,
                updated_tags=updated_tags,
                created_tags=created_tags,
                skipped_tags=skipped_tags,
            )

        finally:
            self.cleanup_temp_refs()
