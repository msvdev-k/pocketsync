import time
from collections.abc import Callable
from typing import Generic, TypeVar

from pocketsync.error import Error
from pocketsync.git_engine import GitRepository
from pocketsync.storage import BundleFile, list_bundles

T = TypeVar("T")
MAX_VISIBLE_BUNDLES = 15
DEFAULT_CACHE_TTL = 0.5


class TimedCache(Generic[T]):
    """Лёгкий TTL-кэш для защиты от дублирующих вызовов за одно отображение меню.

    Attributes:
        _loader: Функция-поставщик актуального значения.
        _ttl: Время жизни кеша значения в секундах.
    """

    def __init__(self, loader: Callable[[], T | None], ttl: float) -> None:
        self._loader = loader
        self._ttl = ttl
        self._value: T | None = None
        self._updated_at: float = 0.0
        self._has_value: bool = False

    def get(self, force: bool = False) -> T | None:
        """Возвращает значение из кэша или обновляет его при истечении TTL.

        Args:
            force: Если True, принудительно обновляет значение, игнорируя TTL.

        Returns:
            Актуальное или кешированное значение типа T.
        """
        now = time.monotonic()
        if force or not self._has_value or (now - self._updated_at) >= self._ttl:
            self._value = self._loader()
            self._updated_at = time.monotonic()
            self._has_value = True
        return self._value

    def invalidate(self) -> None:
        """Принудительно помечает кэш как устаревший."""
        self._has_value = False


class AppContext:
    """Общий контекст приложения для изолированных действий (Action).

    Инкапсулирует доступ к Git-репозиторию и кэширует дорогостоящие проверки
    состояния рабочей ветки и сканирование внешнего носителя.

    Attributes:
        repo: Экземпляр обёртки над текущим Git-репозиторием.
    """

    def __init__(self, repo: GitRepository, cache_ttl: float = DEFAULT_CACHE_TTL) -> None:
        self.repo: GitRepository = repo
        self._branch_cache = TimedCache(self.repo.ensure_clean_branch, ttl=cache_ttl)
        self._bundles_cache = TimedCache(lambda: list_bundles(self.repo.bundle_dir), ttl=cache_ttl)

    def invalidate_cache(self) -> None:
        """Сбрасывает кэш состояния Git и списка пакетов на носителе."""
        self._branch_cache.invalidate()
        self._bundles_cache.invalidate()

    def get_branch_error(self, force: bool = False) -> Error | None:
        """Возвращает ошибку готовности ветки/каталога или None, если всё готово."""
        return self._branch_cache.get(force=force)

    def is_sync_available(self) -> bool:
        """Проверяет, доступны ли операции импорта и экспорта."""
        return self.get_branch_error() is None

    def get_bundles(self, force: bool = False) -> list[BundleFile]:
        """Возвращает список доступных пакетов на носителе (не более MAX_VISIBLE_BUNDLES)."""
        res = self._bundles_cache.get(force=force)
        return [] if isinstance(res, Error) else res[:MAX_VISIBLE_BUNDLES]

    def get_storage_error(self, force: bool = False) -> Error | None:
        """Возвращает ошибку доступа к каталогу пакетов или None при успехе."""
        res = self._bundles_cache.get(force=force)
        return res if isinstance(res, Error) else None
