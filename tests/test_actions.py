import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from pocketsync.actions import StatusAction, ExportAction, EmptyBundlesAction, ImportBundleAction
from pocketsync.error import Error
from pocketsync.git_engine import TagInfo, BundleCreateResult, BundleApplyResult
from pocketsync.storage import BundleFile


class TestStatusAction(unittest.TestCase):
    def setUp(self) -> None:
        self.mock_ctx = MagicMock()
        self.mock_repo = MagicMock()
        self.mock_repo.repo_path = Path("/repo")
        self.mock_repo.bundle_dir = Path("/usb/bundles")
        self.mock_repo.repository_tag = "HP_Lab"
        self.mock_repo.target_branch = "master"
        self.mock_ctx.repo = self.mock_repo

    def test_dynamic_title_reflects_sync_availability(self) -> None:
        action = StatusAction(self.mock_ctx)

        self.mock_ctx.is_sync_available.return_value = True
        self.assertIn("[OK]", action.text)

        self.mock_ctx.is_sync_available.return_value = False
        self.assertIn("[!]", action.text)

    def test_execute_prints_ok_status_and_tags(self) -> None:
        self.mock_ctx.get_branch_error.return_value = None
        self.mock_ctx.get_storage_error.return_value = None
        self.mock_ctx.get_bundles.return_value = [MagicMock(), MagicMock()]
        self.mock_repo.get_all_tags.return_value = [
            TagInfo(name="Office_PC", commit_hash="11111111aaaa", timestamp=1700000000),
            TagInfo(name="HP_Lab", commit_hash="22222222bbbb", timestamp=1700003600),
        ]

        action = StatusAction(self.mock_ctx)
        with patch("pocketsync.actions.output.print") as mock_print:
            should_pause = action.on_action()

        self.assertTrue(should_pause)
        self.mock_ctx.get_branch_error.assert_called_once_with(force=True)
        self.mock_ctx.get_storage_error.assert_called_once_with(force=True)

        printed = "\n".join(str(call.args[0]) for call in mock_print.call_args_list)
        self.assertIn("синхронизация доступна", printed)
        self.assertIn("найдено пакетов: 2", printed)
        self.assertIn("HP_Lab", printed)
        self.assertIn("<-- ТЕКУЩИЙ", printed)

    def test_execute_prints_errors_when_blocked(self) -> None:
        self.mock_ctx.get_branch_error.return_value = Error(code=1, reason="Неверная ветка")
        self.mock_ctx.get_storage_error.return_value = Error(code=1, reason="Флешка не найдена")
        self.mock_ctx.get_bundles.return_value = []
        self.mock_repo.get_all_tags.return_value = Error(code=1, reason="Сбой git tag")

        action = StatusAction(self.mock_ctx)
        with patch("pocketsync.actions.output.print") as mock_print:
            should_pause = action.on_action()

        self.assertTrue(should_pause)
        printed = "\n".join(str(call.args[0]) for call in mock_print.call_args_list)
        self.assertIn("Неверная ветка", printed)
        self.assertIn("Флешка не найдена", printed)
        self.assertIn("Сбой git tag", printed)


class TestExportAction(unittest.TestCase):
    def setUp(self) -> None:
        self.mock_ctx = MagicMock()
        self.mock_repo = MagicMock()
        self.mock_repo.bundle_dir = Path("/usb/bundles")
        self.mock_repo.repository_tag = "HP_Lab"
        self.mock_repo.target_branch = "master"
        self.mock_ctx.repo = self.mock_repo

    def test_titles_and_enabled_binding(self) -> None:
        inc_action = ExportAction(self.mock_ctx, full=False)
        full_action = ExportAction(self.mock_ctx, full=True)

        self.assertIn("Инкрементальный", inc_action.text)
        self.assertIn("Полный", full_action.text)

        self.mock_ctx.is_sync_available.return_value = False
        self.assertFalse(inc_action.enabled)

        self.mock_ctx.is_sync_available.return_value = True
        self.assertTrue(full_action.enabled)

    def test_execute_cancelled_by_user(self) -> None:
        self.mock_repo.resolve_commit_hash.side_effect = ["hash_new", "hash_old"]
        action = ExportAction(self.mock_ctx, full=False)

        with (
            patch("pocketsync.actions.output.input", return_value=""),
            patch("pocketsync.actions.output.print"),
        ):
            should_pause = action.on_action()

        self.assertFalse(should_pause)
        self.mock_repo.create_bundle.assert_not_called()

    def test_warns_when_no_new_commits_for_incremental(self) -> None:
        self.mock_repo.resolve_commit_hash.side_effect = ["same_hash", "same_hash"]
        action = ExportAction(self.mock_ctx, full=False)

        with (
            patch("pocketsync.actions.output.input", return_value="n"),
            patch("pocketsync.actions.output.print") as mock_print,
        ):
            action.on_action()

        printed = "\n".join(str(call.args[0]) for call in mock_print.call_args_list)
        self.assertIn("Новых коммитов", printed)

    def test_execute_success_creates_bundle_and_invalidates_cache(self) -> None:
        self.mock_repo.resolve_commit_hash.side_effect = ["hash_2", "hash_1"]

        with tempfile.TemporaryDirectory() as tmp_dir:
            bundle_path = Path(tmp_dir) / "20270102_120000_to_20270102_130000.bundle"
            bundle_path.write_bytes(b"x" * 2048)

            self.mock_repo.create_bundle.return_value = BundleCreateResult(
                bundle_path=bundle_path,
                is_full=False,
                tags_included=["Office_PC", "HP_Lab"],
            )

            action = ExportAction(self.mock_ctx, full=False)
            with (
                patch("pocketsync.actions.output.input", return_value="н"),
                patch("pocketsync.actions.output.print") as mock_print,
            ):
                should_pause = action.on_action()

        self.assertTrue(should_pause)
        self.mock_repo.create_bundle.assert_called_once_with(full=False)
        self.mock_ctx.invalidate_cache.assert_called_once()

        printed = "\n".join(str(call.args[0]) for call in mock_print.call_args_list)
        self.assertIn("Пакет успешно создан", printed)
        self.assertIn(bundle_path.name, printed)
        self.assertIn("2.00 КиБ", printed)
        self.assertIn("Office_PC, HP_Lab", printed)

    def test_execute_handles_git_error(self) -> None:
        self.mock_repo.resolve_commit_hash.side_effect = ["hash_2", "hash_1"]
        self.mock_repo.create_bundle.return_value = Error(code=1, reason="Сбой упаковки")

        action = ExportAction(self.mock_ctx, full=True)
        with (
            patch("pocketsync.actions.output.input", return_value="Y"),
            patch("pocketsync.actions.output.print") as mock_print,
        ):
            should_pause = action.on_action()

        self.assertTrue(should_pause)
        self.mock_ctx.invalidate_cache.assert_called_once()
        printed = "\n".join(str(call.args[0]) for call in mock_print.call_args_list)
        self.assertIn("[Ошибка] Сбой упаковки", printed)


class TestEmptyBundlesAction(unittest.TestCase):
    def setUp(self) -> None:
        self.mock_ctx = MagicMock()

    def test_always_disabled(self) -> None:
        action = EmptyBundlesAction(self.mock_ctx)
        self.assertFalse(action.enabled)

    def test_hidden_when_bundles_exist(self) -> None:
        self.mock_ctx.get_bundles.return_value = [MagicMock()]
        action = EmptyBundlesAction(self.mock_ctx)
        self.assertFalse(action.visible)

    def test_visible_and_shows_empty_message_when_no_bundles(self) -> None:
        self.mock_ctx.get_bundles.return_value = []
        self.mock_ctx.get_storage_error.return_value = None

        action = EmptyBundlesAction(self.mock_ctx)
        self.assertTrue(action.visible)
        self.assertIn("нет доступных .bundle файлов", action.text)

    def test_shows_first_line_of_storage_error(self) -> None:
        self.mock_ctx.get_bundles.return_value = []
        self.mock_ctx.get_storage_error.return_value = Error(
            code=1,
            reason="Каталог с пакетами не найден:\n  E:/bundles",
        )

        action = EmptyBundlesAction(self.mock_ctx)
        self.assertTrue(action.visible)
        self.assertEqual(action.text, "[!] Каталог с пакетами не найден:")


class TestImportBundleAction(unittest.TestCase):
    def setUp(self) -> None:
        self.mock_ctx = MagicMock()
        self.mock_repo = MagicMock()
        self.mock_repo.target_branch = "master"
        self.mock_ctx.repo = self.mock_repo

        self.bundle_0 = BundleFile(
            path=Path("/usb/20270102_100000_to_20270102_110000.bundle"),
            name="20270102_100000_to_20270102_110000.bundle",
            size_bytes=4096,
            mtime=1700000000.0,
        )

    def test_visibility_text_and_enabled_state(self) -> None:
        self.mock_ctx.get_bundles.return_value = [self.bundle_0]
        self.mock_ctx.is_sync_available.return_value = True

        slot_0 = ImportBundleAction(self.mock_ctx, slot_index=0)
        slot_1 = ImportBundleAction(self.mock_ctx, slot_index=1)

        self.assertTrue(slot_0.visible)
        self.assertTrue(slot_0.enabled)
        self.assertIn(self.bundle_0.name, slot_0.text)
        self.assertIn("4.00 КиБ", slot_0.text)

        self.assertFalse(slot_1.visible)
        self.assertEqual(slot_1.text, "")

    def test_execute_when_bundle_disappeared(self) -> None:
        self.mock_ctx.get_bundles.return_value = []
        action = ImportBundleAction(self.mock_ctx, slot_index=0)

        with patch("pocketsync.actions.output.print") as mock_print:
            should_pause = action.on_action()

        self.assertTrue(should_pause)
        self.mock_repo.apply_bundle.assert_not_called()
        printed = "\n".join(str(call.args[0]) for call in mock_print.call_args_list)
        self.assertIn("больше не доступен", printed)

    def test_execute_cancelled_by_user(self) -> None:
        self.mock_ctx.get_bundles.return_value = [self.bundle_0]
        action = ImportBundleAction(self.mock_ctx, slot_index=0)

        with (
            patch("pocketsync.actions.output.input", return_value=""),
            patch("pocketsync.actions.output.print"),
        ):
            should_pause = action.on_action()

        self.assertFalse(should_pause)
        self.mock_repo.apply_bundle.assert_not_called()

    def test_execute_success_applies_bundle_and_prints_report(self) -> None:
        self.mock_ctx.get_bundles.return_value = [self.bundle_0]
        self.mock_repo.apply_bundle.return_value = BundleApplyResult(
            bundle_path=self.bundle_0.path,
            branch_updated=True,
            updated_tags=["HP_Lab"],
            created_tags=["New_PC"],
            skipped_tags=["Old_PC"],
        )

        action = ImportBundleAction(self.mock_ctx, slot_index=0)
        with (
            patch("pocketsync.actions.output.input", return_value="y"),
            patch("pocketsync.actions.output.print") as mock_print,
        ):
            should_pause = action.on_action()

        self.assertTrue(should_pause)
        self.mock_repo.apply_bundle.assert_called_once_with(self.bundle_0.path)
        self.mock_ctx.invalidate_cache.assert_called_once()

        printed = "\n".join(str(call.args[0]) for call in mock_print.call_args_list)
        self.assertIn("Синхронизация завершена", printed)
        self.assertIn("обновлена", printed)
        self.assertIn("HP_Lab", printed)
        self.assertIn("New_PC", printed)
        self.assertIn("Old_PC", printed)

    def test_execute_handles_apply_error(self) -> None:
        self.mock_ctx.get_bundles.return_value = [self.bundle_0]
        self.mock_repo.apply_bundle.return_value = Error(code=1, reason="Расхождение истории")

        action = ImportBundleAction(self.mock_ctx, slot_index=0)
        with (
            patch("pocketsync.actions.output.input", return_value="Н"),
            patch("pocketsync.actions.output.print") as mock_print,
        ):
            should_pause = action.on_action()

        self.assertTrue(should_pause)
        self.mock_ctx.invalidate_cache.assert_called_once()
        printed = "\n".join(str(call.args[0]) for call in mock_print.call_args_list)
        self.assertIn("[Ошибка] Расхождение истории", printed)


if __name__ == "__main__":
    unittest.main()
