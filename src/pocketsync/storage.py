from dataclasses import dataclass
from pathlib import Path

from pocketsync.error import Error


@dataclass(frozen=True, slots=True, eq=False, match_args=False)
class BundleFile:
    """Метаданные найденного файла пакета (.bundle) на внешнем носителе.

    Используется для отображения списка доступных пакетов в интерфейсе,
    форматирования их размера и сортировки от самых свежих к более старым.

    Attributes:
        path: Полный абсолютный путь к файлу пакета на диске или флеш-накопителе
        name: Имя файла с расширением (например, '20261226_143000_to_20261227_091500.bundle')
        size_bytes: Размер файла в байтах (для передачи в FileSizeLabel)
        mtime: Время последней модификации файла в формате UNIX timestamp (в секундах)
    """

    path: Path
    name: str
    size_bytes: int
    mtime: float


def list_bundles(bundle_dir: Path) -> list[BundleFile] | Error:
    """Возвращает список .bundle файлов в каталоге, отсортированный от новых к старым.

    Args:
        bundle_dir: Путь к каталогу хранения пакетов на внешнем носителе.

    Returns:
        Список объектов BundleFile или Error при недоступности каталога.
    """
    try:
        if not bundle_dir.exists():
            return Error(code=1, reason=f"Каталог с пакетами не найден:\n  {bundle_dir}")

        if not bundle_dir.is_dir():
            return Error(code=1, reason=f"Указанный путь не является каталогом:\n  {bundle_dir}")

        bundles: list[BundleFile] = []
        for entry in bundle_dir.iterdir():
            if entry.suffix.lower() != ".bundle":
                continue

            try:
                # Игнорируем символические ссылки для защиты от выхода за пределы каталога
                if entry.is_symlink() or not entry.is_file():
                    continue
                stat = entry.stat()
            except OSError:
                # Пропускаем файл, если он был удалён или заблокирован во время сканирования
                continue

            bundles.append(
                BundleFile(
                    path=entry.resolve(),
                    name=entry.name,
                    size_bytes=stat.st_size,
                    mtime=stat.st_mtime,
                )
            )
    except OSError as e:
        return Error(code=1, reason=f"Ошибка доступа к каталогу пакетов:\n  {e}")

    # Сортируем по имени в обратном порядке (хронологический формат YYYYMMDD_HHMMSS_to_...),
    # а при совпадении имён — по времени модификации файла
    bundles.sort(key=lambda b: (b.name, b.mtime), reverse=True)

    return bundles
