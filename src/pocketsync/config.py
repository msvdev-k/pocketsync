import json
import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_BUNDLE_DIR = "УКАЖИТЕ_ПУТЬ_К_КАТАЛОГУ_С_ПАКЕТАМИ"
DEFAULT_REPOSITORY_TAG = "УКАЖИТЕ_ТЕГ_ТЕКУЩЕГО_РЕПОЗИТОРИЯ"

CONFIG_FILENAME = "pocketsync.json"

KEY_BUNDLE_DIR = "bundle_dir"
KEY_REPOSITORY_TAG = "repository_tag"

# Разрешаем буквы, цифры, '_', '-', '.', '/', но запрещаем '-' в начале и '..'
VALID_TAG_RE = re.compile(r"^[A-Za-z0-9_./][A-Za-z0-9_./-]*$")


@dataclass(frozen=True, slots=True, eq=False, match_args=False)
class AppConfig:
    repo_path: Path
    git_dir: Path
    config_path: Path
    bundle_dir: Path
    repository_tag: str


@dataclass(frozen=True, slots=True, eq=False, match_args=False)
class FetchError:
    code: int
    reason: str


def create_template(config_path: Path) -> None:
    """Создает шаблонный файл конфигурации."""
    template = {
        KEY_BUNDLE_DIR: DEFAULT_BUNDLE_DIR,
        KEY_REPOSITORY_TAG: DEFAULT_REPOSITORY_TAG,
    }
    with config_path.open("w", encoding="utf-8") as f:
        json.dump(template, f, ensure_ascii=False, indent=4)


def is_valid_git_tag(tag: str) -> bool:
    """Проверяет, безопасен ли тег для передачи в CLI-команды Git."""
    if not VALID_TAG_RE.match(tag):
        return False
    if ".." in tag or tag.endswith(".") or tag.endswith(".lock") or "//" in tag:
        return False
    return True


def load_config(repo_dir: Path) -> AppConfig | FetchError:
    """Проверяет репозиторий и загружает конфигурацию из .git/pocketsync.json.

    Если файл отсутствует или содержит шаблонные значения — возвращает описание ошибки
    """
    repo_path = repo_dir.resolve()
    git_dir = repo_path / ".git"

    if not repo_path.is_dir() or not git_dir.is_dir():
        err = f"Ошибка: указанный путь не является Git-репозиторием:\n  {repo_path}\n"
        return FetchError(code=1, reason=err)

    config_path = git_dir / CONFIG_FILENAME

    # 1. Первый запуск — файла еще нет
    if not config_path.exists():
        try:
            create_template(config_path)
        except OSError as e:
            return FetchError(code=1, reason=f"Не удалось создать файл конфигурации: {e}\n")

        err = (
            "Создан шаблонный файл конфигурации:\n"
            f"  {config_path}\n\n"
            "Откройте его в текстовом редакторе и заполните:\n"
            f"  - '{KEY_BUNDLE_DIR}'  — путь к каталогу с пакетами синхронизации\n"
            f"  - '{KEY_REPOSITORY_TAG}' — уникальный тег текущего репозитория\n\n"
            "После сохранения файла запустите программу повторно.\n"
        )
        return FetchError(code=0, reason=err)

    # 2. Чтение существующего файла
    if not config_path.is_file():
        err = f"Ошибка: путь конфигурации не является файлом:\n  {config_path}\n"
        return FetchError(code=1, reason=err)

    try:
        raw_text = config_path.read_text(encoding="utf-8")
        data = json.loads(raw_text)

    except UnicodeDecodeError:
        err = f"Ошибка кодировки: сохраните файл конфигурации в UTF-8:\n  {config_path}\n"
        return FetchError(code=1, reason=err)

    except OSError as e:
        err = f"Не удалось прочитать файл конфигурации:\n  {config_path}\nДетали: {e}\n"
        return FetchError(code=1, reason=err)

    except json.JSONDecodeError as e:
        err = (
            f"Ошибка синтаксиса JSON в файле конфигурации:\n  {config_path}\n"
            f"Детали: {e}\n"
            "Подсказка: в Windows используйте прямые слэши (E:/bundles) или двойные обратные (E:\\\\bundles).\n"
        )
        return FetchError(code=1, reason=err)

    if not isinstance(data, dict):
        err = (
            f"Ошибка структуры файла конфигурации:\n  {config_path}\n\n"
            "Удалите файл и запустите программу повторно для создания шаблона.\n"
        )
        return FetchError(code=1, reason=err)

    if not isinstance(data.get(KEY_BUNDLE_DIR), str):
        err = "В файле конфигурации необходимо определить путь к каталогу с пакетами\n"
        return FetchError(code=1, reason=err)

    if not isinstance(data.get(KEY_REPOSITORY_TAG), str):
        err = (
            "В файле конфигурации необходимо указать тег текущего репозитория.\n"
            "Тег необходимо указать в виде строки содержащей только:\n"
            "  латинские буквы, цифры, '-', '_', '.', '/' (не начиная с '-').\n"
        )
        return FetchError(code=1, reason=err)

    bundle_dir_raw = str(data.get(KEY_BUNDLE_DIR, "")).strip()
    repository_tag = str(data.get(KEY_REPOSITORY_TAG, "")).strip()

    # 3. Проверка, что пользователь изменил шаблонные значения
    if (
            not bundle_dir_raw
            or not repository_tag
            or bundle_dir_raw == DEFAULT_BUNDLE_DIR
            or repository_tag == DEFAULT_REPOSITORY_TAG
    ):
        err = (
            "Файл конфигурации еще не настроен:\n"
            f"  {config_path}\n\n"
            f"Пожалуйста, замените шаблонные значения в '{KEY_BUNDLE_DIR}' и '{KEY_REPOSITORY_TAG}' "
            "на реальные и перезапустите программу.\n"
        )
        return FetchError(code=0, reason=err)

    # 4. Валидация пути к каталогу с пакетами
    bundle_dir = Path(bundle_dir_raw).resolve()
    if bundle_dir.is_relative_to(repo_path):
        err = f"Каталогу с пакетами не должен находится в рабочей директории:\n  {repo_path}\n"
        return FetchError(code=1, reason=err)

    # 5. Валидация тега для защиты от некорректных/опасных аргументов Git
    if not is_valid_git_tag(repository_tag):
        err = (
            f"Некорректный тег '{repository_tag}' в конфигурации.\n"
            "Используйте только латинские буквы, цифры, '-', '_', '.', '/' (не начиная с '-').\n"
        )
        return FetchError(code=1, reason=err)

    return AppConfig(
        repo_path=repo_path,
        git_dir=git_dir,
        config_path=config_path,
        bundle_dir=bundle_dir,
        repository_tag=repository_tag
    )
