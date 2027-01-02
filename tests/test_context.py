import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from pocketsync.context import AppContext, MAX_VISIBLE_BUNDLES, TimedCache
from pocketsync.error import Error
from pocketsync.storage import BundleFile


class TestContext(unittest.TestCase):
    def test_timed_cache_hits_and_expires(self) -> None:
        calls = 0

        def loader() -> int:
            nonlocal calls
            calls += 1
            return calls

        cache = TimedCache(loader, ttl=0.05)
        self.assertEqual(cache.get(), 1)
        self.assertEqual(cache.get(), 1)
        self.assertEqual(calls, 1)

        time.sleep(0.06)
        self.assertEqual(cache.get(), 2)
        self.assertEqual(calls, 2)

        cache.invalidate()
        self.assertEqual(cache.get(), 3)

    def test_app_context_caches_branch_and_limits_bundles(self) -> None:
        mock_repo = MagicMock()
        mock_repo.bundle_dir = Path("/usb")
        mock_repo.ensure_clean_branch.return_value = None

        fake_bundles = [
            BundleFile(path=Path(f"/usb/{i}.bundle"), name=f"{i}.bundle", size_bytes=100, mtime=float(i))
            for i in range(20)
        ]

        with patch("pocketsync.context.list_bundles", return_value=fake_bundles) as mock_list:
            ctx = AppContext(mock_repo, cache_ttl=1.0)

            self.assertTrue(ctx.is_sync_available())
            self.assertTrue(ctx.is_sync_available())
            mock_repo.ensure_clean_branch.assert_called_once()

            bundles = ctx.get_bundles()
            self.assertEqual(len(bundles), MAX_VISIBLE_BUNDLES)
            self.assertIsNone(ctx.get_storage_error())
            mock_list.assert_called_once()

    def test_app_context_handles_errors(self) -> None:
        mock_repo = MagicMock()
        mock_repo.bundle_dir = Path("/usb")
        mock_repo.ensure_clean_branch.return_value = Error(code=1, reason="Грязный каталог")

        with patch("pocketsync.context.list_bundles", return_value=Error(code=1, reason="Нет флешки")):
            ctx = AppContext(mock_repo, cache_ttl=1.0)

            self.assertFalse(ctx.is_sync_available())
            self.assertEqual(ctx.get_bundles(), [])
            err = ctx.get_storage_error()
            self.assertIsNotNone(err)
            assert err is not None
            self.assertEqual(err.reason, "Нет флешки")


if __name__ == "__main__":
    unittest.main()
