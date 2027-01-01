import os
import tempfile
import unittest
from pathlib import Path

from pocketsync.error import Error
from pocketsync.storage import list_bundles


class TestStorage(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp_dir.name)

    def tearDown(self) -> None:
        self._tmp_dir.cleanup()

    def test_non_existent_directory(self) -> None:
        missing = self.root / "missing_usb"
        res = list_bundles(missing)
        self.assertIsInstance(res, Error)
        self.assertEqual(res.code, 1)

    def test_path_is_file_not_directory(self) -> None:
        file_path = self.root / "not_a_dir.txt"
        file_path.write_text("data", encoding="utf-8")

        res = list_bundles(file_path)
        self.assertIsInstance(res, Error)
        self.assertEqual(res.code, 1)

    def test_empty_directory(self) -> None:
        res = list_bundles(self.root)
        self.assertIsInstance(res, list)
        self.assertEqual(res, [])

    def test_filters_only_bundle_files_and_ignores_dirs(self) -> None:
        (self.root / "20261226_100000_to_20261226_110000.bundle").write_bytes(b"123")
        (self.root / "UPPERCASE.BUNDLE").write_bytes(b"12345")
        (self.root / "readme.txt").write_text("ignore", encoding="utf-8")
        (self.root / "fake_dir.bundle").mkdir()

        res = list_bundles(self.root)
        self.assertIsInstance(res, list)
        assert isinstance(res, list)

        names = [b.name for b in res]
        self.assertEqual(len(names), 2)
        self.assertIn("20261226_100000_to_20261226_110000.bundle", names)
        self.assertIn("UPPERCASE.BUNDLE", names)

    def test_sorting_newest_first(self) -> None:
        old_file = self.root / "20261225_090000_to_20261225_100000.bundle"
        new_file = self.root / "20261227_090000_to_20261227_100000.bundle"
        old_file.write_bytes(b"old")
        new_file.write_bytes(b"new_data")

        res = list_bundles(self.root)
        assert isinstance(res, list)

        self.assertEqual(len(res), 2)
        self.assertEqual(res[0].name, new_file.name)
        self.assertEqual(res[0].size_bytes, 8)
        self.assertEqual(res[1].name, old_file.name)
        self.assertEqual(res[1].size_bytes, 3)

    def test_ignores_symlinks(self) -> None:
        target = self.root / "secret.txt"
        target.write_text("secret", encoding="utf-8")
        symlink_path = self.root / "evil.bundle"

        try:
            os.symlink(target, symlink_path)
        except (OSError, NotImplementedError):
            self.skipTest("Создание символических ссылок не поддерживается в текущей ОС/правах")

        res = list_bundles(self.root)
        assert isinstance(res, list)
        self.assertEqual(res, [])


if __name__ == "__main__":
    unittest.main()
