import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pocketsync.config import (
    CONFIG_FILENAME,
    DEFAULT_BUNDLE_DIR,
    DEFAULT_REPOSITORY_TAG,
    KEY_BUNDLE_DIR,
    KEY_REPOSITORY_TAG,
    AppConfig,
    FetchError,
    is_valid_git_tag,
    load_config,
)


class TestTagValidation(unittest.TestCase):
    def test_valid_tags(self) -> None:
        valid_tags = [
            "pc-home",
            "work_laptop",
            "sync/node1",
            "v1.0.2",
            "PC1",
            "machine.alpha-2",
        ]
        for tag in valid_tags:
            with self.subTest(tag=tag):
                self.assertTrue(is_valid_git_tag(tag))

    def test_invalid_tags(self) -> None:
        invalid_tags = [
            "",
            "-flag",
            "--force",
            "tag with spaces",
            "tag..range",
            "tag//double",
            "tag.",
            "tag.lock",
            "tag:colon",
            "tag~1",
            "tag^2",
            "tag?*",
            "tag\\slash",
            "тег_кириллицей",
        ]
        for tag in invalid_tags:
            with self.subTest(tag=tag):
                self.assertFalse(is_valid_git_tag(tag))


class TestLoadConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name).resolve()
        self.repo_dir = self.root / "my_repo"
        self.git_dir = self.repo_dir / ".git"
        self.repo_dir.mkdir()
        self.git_dir.mkdir()
        self.config_path = self.git_dir / CONFIG_FILENAME
        self.external_bundles = self.root / "usb_bundles"
        self.external_bundles.mkdir()

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _write_config(self, payload: object) -> None:
        self.config_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=4),
            encoding="utf-8",
        )

    def test_non_existent_repo_dir(self) -> None:
        result = load_config(self.root / "missing_dir")
        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_dir_without_git_folder(self) -> None:
        plain_dir = self.root / "plain"
        plain_dir.mkdir()
        result = load_config(plain_dir)
        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_first_run_creates_template(self) -> None:
        self.assertFalse(self.config_path.exists())
        result = load_config(self.repo_dir)

        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 0)
        self.assertTrue(self.config_path.is_file())

        created_data = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(created_data[KEY_BUNDLE_DIR], DEFAULT_BUNDLE_DIR)
        self.assertEqual(created_data[KEY_REPOSITORY_TAG], DEFAULT_REPOSITORY_TAG)

    def test_first_run_os_error_on_create(self) -> None:
        with patch("pathlib.Path.open", side_effect=OSError("Permission denied")):
            result = load_config(self.repo_dir)

        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_config_path_is_directory(self) -> None:
        self.config_path.mkdir()
        result = load_config(self.repo_dir)
        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_invalid_encoding(self) -> None:
        self.config_path.write_bytes(b"\xff\xfe\xfd")
        result = load_config(self.repo_dir)
        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_os_error_on_read(self) -> None:
        self.config_path.write_text("{}", encoding="utf-8")
        with patch("pathlib.Path.read_text", side_effect=OSError("Read failed")):
            result = load_config(self.repo_dir)

        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_invalid_json_syntax(self) -> None:
        self.config_path.write_text("{ broken json", encoding="utf-8")
        result = load_config(self.repo_dir)
        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_json_root_is_not_dict(self) -> None:
        self._write_config(["list", "instead", "of", "dict"])
        result = load_config(self.repo_dir)
        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_non_string_fields(self) -> None:
        cases = [
            {KEY_BUNDLE_DIR: None, KEY_REPOSITORY_TAG: "node1"},
            {KEY_BUNDLE_DIR: 123, KEY_REPOSITORY_TAG: "node1"},
            {KEY_BUNDLE_DIR: str(self.external_bundles), KEY_REPOSITORY_TAG: None},
            {KEY_BUNDLE_DIR: str(self.external_bundles), KEY_REPOSITORY_TAG: 123},
            {KEY_BUNDLE_DIR: str(self.external_bundles), KEY_REPOSITORY_TAG: ["node1"]},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                self._write_config(payload)
                result = load_config(self.repo_dir)
                self.assertIsInstance(result, FetchError)
                self.assertEqual(result.code, 1)

    def test_unmodified_template_or_empty_values(self) -> None:
        cases = [
            {KEY_BUNDLE_DIR: DEFAULT_BUNDLE_DIR, KEY_REPOSITORY_TAG: DEFAULT_REPOSITORY_TAG},
            {KEY_BUNDLE_DIR: str(self.external_bundles), KEY_REPOSITORY_TAG: DEFAULT_REPOSITORY_TAG},
            {KEY_BUNDLE_DIR: DEFAULT_BUNDLE_DIR, KEY_REPOSITORY_TAG: "node1"},
            {KEY_BUNDLE_DIR: "   ", KEY_REPOSITORY_TAG: "node1"},
            {KEY_BUNDLE_DIR: str(self.external_bundles), KEY_REPOSITORY_TAG: ""},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                self._write_config(payload)
                result = load_config(self.repo_dir)
                self.assertIsInstance(result, FetchError)
                self.assertEqual(result.code, 0)

    def test_bundle_dir_inside_repo_rejected(self) -> None:
        inside_dir = self.repo_dir / "bundles"
        self._write_config({
            KEY_BUNDLE_DIR: str(inside_dir),
            KEY_REPOSITORY_TAG: "node1",
        })
        result = load_config(self.repo_dir)
        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_bundle_dir_equals_repo_rejected(self) -> None:
        self._write_config({
            KEY_BUNDLE_DIR: ".",
            KEY_REPOSITORY_TAG: "node1",
        })
        with patch("pathlib.Path.resolve", side_effect=[self.repo_dir, self.repo_dir]):
            result = load_config(self.repo_dir)
        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_invalid_repository_tag_rejected(self) -> None:
        self._write_config({
            KEY_BUNDLE_DIR: str(self.external_bundles),
            KEY_REPOSITORY_TAG: "--malicious-flag",
        })
        result = load_config(self.repo_dir)
        self.assertIsInstance(result, FetchError)
        self.assertEqual(result.code, 1)

    def test_valid_config_loaded_successfully(self) -> None:
        self._write_config({
            KEY_BUNDLE_DIR: f"  {self.external_bundles}  ",
            KEY_REPOSITORY_TAG: "  work-pc-01  ",
        })
        result = load_config(self.repo_dir)

        self.assertIsInstance(result, AppConfig)
        self.assertEqual(result.repo_path, self.repo_dir)
        self.assertEqual(result.git_dir, self.git_dir)
        self.assertEqual(result.config_path, self.config_path)
        self.assertEqual(result.bundle_dir, self.external_bundles)
        self.assertEqual(result.repository_tag, "work-pc-01")


if __name__ == "__main__":
    unittest.main()
