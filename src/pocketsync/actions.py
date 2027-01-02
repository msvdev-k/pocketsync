from datetime import datetime, timezone

from menucraft import Action, output, FileSizeLabel

from pocketsync.context import AppContext
from pocketsync.error import Error


def _format_ts(ts: int) -> str:
    """Форматирует UNIX timestamp в локальное читаемое время."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone()
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _confirm_action(prompt: str) -> bool:
    """Запрашивает подтверждение операции (Y/н + Enter). Пустой ввод отменяет действие."""
    answer = output.input(f"\n{prompt} [y/N]: ").strip()
    return answer in ("y", "Y", "н", "Н")


class StatusAction(Action):
    """Действие вывода полной диагностики репозитория, носителя и тегов узлов.

    Динамически меняет свой заголовок в зависимости от готовности ветки и рабочего
    каталога. При активации принудительно обновляет кэш контекста и выводит причины
    блокировки операций (если они есть), статус каталога пакетов и хронологию узлов.

    Attributes:
        _ctx: Общий контекст приложения с доступом к репозиторию и кэшу.
    """

    def __init__(self, ctx: AppContext) -> None:
        """Инициализирует действие диагностики.

        Args:
            ctx: Экземпляр контекста приложения.
        """
        super().__init__(text=self._get_text, action=self._execute)
        self._ctx = ctx

    def _get_text(self) -> str:
        """Формирует заголовок пункта меню с индикатором готовности."""
        if self._ctx.is_sync_available():
            return "Статус и узлы синхронизации [OK]"
        return "Статус и узлы синхронизации [!] Требуется внимание"

    def _execute(self) -> bool:
        """Собирает и выводит отчёт о состоянии ветки, флешки и синхронизированных тегов.

        Returns:
            Всегда True, чтобы MenuCraft ожидал подтверждения (Enter) перед возвратом.
        """
        # При входе в статус принудительно обновляем кэш, чтобы показать самую свежую картину
        branch_err = self._ctx.get_branch_error(force=True)
        storage_err = self._ctx.get_storage_error(force=True)
        bundles = self._ctx.get_bundles()
        repo = self._ctx.repo

        output.print(f"\nРепозиторий     : {repo.repo_path}")
        output.print(f"Каталог пакетов : {repo.bundle_dir}")
        output.print(f"Текущий тег     : {repo.repository_tag} (ветка: {repo.target_branch})\n")

        if branch_err is not None:
            output.print(f"[!] Операции импорта/экспорта заблокированы:\n    {branch_err.reason}\n")
        else:
            output.print("[OK] Рабочий каталог чист, синхронизация доступна.\n")

        if storage_err is not None:
            output.print(f"[!] Внешний носитель:\n    {storage_err.reason}\n")
        else:
            output.print(f"[OK] Внешний носитель доступен (найдено пакетов: {len(bundles)}).\n")

        tags = repo.get_all_tags()
        if isinstance(tags, Error):
            output.print(f"[Ошибка] Не удалось получить список тегов: {tags.reason}")
            return True

        if not tags:
            output.print("Теги синхронизации пока не созданы.")
            return True

        output.print("Состояние узлов (от старых к новым):")
        for tag in tags:
            mark = " <-- ТЕКУЩИЙ" if tag.name == repo.repository_tag else ""
            output.print(
                f"  • {tag.name:<20} | {_format_ts(tag.timestamp)} | {tag.commit_hash[:8]}{mark}"
            )

        return True


class ExportAction(Action):
    """Действие выгрузки изменений репозитория в .bundle пакет на внешний носитель.

    Поддерживает два режима: инкрементальный пакет (изменения от самого раннего
    тега синхронизации) и полный пакет (вся история целевой ветки). Пункт меню
    автоматически блокируется, если рабочий каталог не чист или открыта не та ветка.

    Attributes:
        _ctx: Общий контекст приложения с доступом к репозиторию и кэшу.
        _full: Флаг режима выгрузки (True — полная история, False — инкрементальный).
    """

    def __init__(self, ctx: AppContext, full: bool) -> None:
        """Инициализирует действие экспорта пакета.

        Args:
            ctx: Экземпляр контекста приложения
            full: Если True, создаётся полный пакет всей истории ветки
        """
        self._ctx: AppContext = ctx
        self._full: bool = full
        title = ("Экспорт полной истории (Полный пакет)" if full else
                 "Экспорт изменений (Инкрементальный пакет)")
        super().__init__(text=title, action=self._execute, enabled=self._ctx.is_sync_available)

    def _execute(self) -> bool:
        """Запрашивает подтверждение, создаёт .bundle файл и выводит сводку.

        Returns:
            Всегда True для ожидания нажатия Enter перед возвратом в меню.
        """
        repo = self._ctx.repo

        head_hash = repo.resolve_commit_hash(repo.target_branch)
        tag_hash = repo.resolve_commit_hash(f"refs/tags/{repo.repository_tag}")
        if not self._full and head_hash and head_hash == tag_hash:
            output.print(
                f"\n[!] Новых коммитов с момента последней выгрузки '{repo.repository_tag}' нет."
            )

        mode_label = "ПОЛНЫЙ" if self._full else "инкрементальный"
        if not _confirm_action(f"Выгрузить {mode_label} пакет изменений в '{repo.bundle_dir}'?"):
            return False

        output.print("Формирование пакета...")
        res = repo.create_bundle(full=self._full)
        self._ctx.invalidate_cache()

        if isinstance(res, Error):
            output.print(f"\n[Ошибка] {res.reason}")
            return True

        try:
            size_str = str(FileSizeLabel(res.bundle_path.stat().st_size))
        except OSError:
            size_str = "неизвестен"

        kind_str = "Полный (вся история)" if res.is_full else "Инкрементальный"
        tags_str = ", ".join(res.tags_included) if res.tags_included else "нет"

        output.print("\n[OK] Пакет успешно создан:")
        output.print(f"  Файл   : {res.bundle_path.name}")
        output.print(f"  Тип    : {kind_str}")
        output.print(f"  Размер : {size_str}")
        output.print(f"  Теги   : {tags_str}")

        return True


class EmptyBundlesAction(Action):
    """Информационный пункт-заглушка в меню импорта при отсутствии пакетов.

    Отображается только тогда, когда список доступных пакетов пуст или возникла
    ошибка доступа к каталогу на внешнем носителе. Всегда неактивен (enabled=False).

    Attributes:
        _ctx: Общий контекст приложения для получения списка пакетов и ошибок носителя.
    """

    def __init__(self, ctx: AppContext) -> None:
        """Инициализирует информационный пункт подменю импорта.

        Args:
            ctx: Экземпляр контекста приложения.
        """
        self._ctx: AppContext = ctx
        super().__init__(
            text=self._get_text,
            action=lambda: False,
            enabled=False,
            visible=self._is_visible,
        )

    def _is_visible(self) -> bool:
        """Возвращает True, если доступных пакетов для импорта нет."""
        return len(self._ctx.get_bundles()) == 0

    def _get_text(self) -> str:
        """Возвращает причину недоступности носителя или сообщение об отсутствии пакетов."""
        err = self._ctx.get_storage_error()
        if err is not None:
            first_line = err.reason.splitlines()[0].strip()
            return f"[!] {first_line}"
        return "В каталоге пакетов нет доступных .bundle файлов"


class ImportBundleAction(Action):
    """Действие применения конкретного .bundle пакета из слота подменю импорта.

    Каждый экземпляр привязан к фиксированному индексу в отсортированном списке
    актуальных пакетов на внешнем носителе. Автоматически скрывается, если пакетов
    меньше, чем индекс слота, и блокируется при неготовности рабочей ветки.

    Attributes:
        _ctx: Общий контекст приложения с доступом к репозиторию и кэшу.
        _slot_index: Порядковый индекс пакета в списке актуальных (от 0).
    """

    def __init__(self, ctx: AppContext, slot_index: int) -> None:
        """Инициализирует слот импорта пакета.

        Args:
            ctx: Экземпляр контекста приложения
            slot_index: Позиция пакета в списке (0 — самый свежий пакет)
        """
        self._ctx: AppContext = ctx
        self._slot_index: int = slot_index
        super().__init__(
            text=self._get_text,
            action=self._execute,
            enabled=self._ctx.is_sync_available,
            visible=self._is_visible,
        )

    def _is_visible(self) -> bool:
        """Возвращает True, если в актуальном списке есть пакет для данного слота."""
        return self._slot_index < len(self._ctx.get_bundles())

    def _get_text(self) -> str:
        """Формирует отображаемое имя файла и его размер через FileSizeLabel."""
        bundles = self._ctx.get_bundles()
        if self._slot_index >= len(bundles):
            return ""
        bundle = bundles[self._slot_index]
        return f"{bundle.name} ({FileSizeLabel(bundle.size_bytes)})"

    def _execute(self) -> bool:
        """Запрашивает подтверждение, применяет выбранный .bundle и выводит отчёт.

        Returns:
            False при отмене операции пользователем, иначе True для ожидания Enter.
        """
        bundles = self._ctx.get_bundles(force=True)
        if self._slot_index >= len(bundles):
            output.print("\n[!] Выбранный пакет больше не доступен на носителе.")
            return True

        bundle = bundles[self._slot_index]
        size_str = str(FileSizeLabel(bundle.size_bytes))

        if not _confirm_action(f"Применить пакет '{bundle.name}' ({size_str})?"):
            return False

        output.print("Проверка и применение пакета...")
        res = self._ctx.repo.apply_bundle(bundle.path)
        self._ctx.invalidate_cache()

        if isinstance(res, Error):
            output.print(f"\n[Ошибка] {res.reason}")
            return True

        branch_state = "обновлена" if res.branch_updated else "уже актуальна"
        output.print("\n[OK] Синхронизация завершена:")
        output.print(f"  Ветка '{self._ctx.repo.target_branch}': {branch_state}")

        if res.updated_tags:
            output.print(f"  Обновлены теги : {', '.join(res.updated_tags)}")
        if res.created_tags:
            output.print(f"  Новые теги     : {', '.join(res.created_tags)}")
        if res.skipped_tags:
            output.print(f"  Без изменений  : {', '.join(res.skipped_tags)}")

        return True
