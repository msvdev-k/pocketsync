import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from pocketsync.config import AppConfig
from pocketsync.error import Error
from pocketsync.main import main, parse_args


class TestMain(unittest.TestCase):
    def test_parse_args_defaults(self) -> None:
        args = parse_args([])
        self.assertEqual(args.repo_path, Path("."))
        self.assertEqual(args.branch, "master")

    def test_parse_args_custom(self) -> None:
        args = parse_args(["/tmp/repo", "-b", "develop"])
        self.assertEqual(args.repo_path, Path("/tmp/repo"))
        self.assertEqual(args.branch, "develop")

    def test_parse_args_version(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            parse_args(["--version"])
        self.assertEqual(ctx.exception.code, 0)

    def test_main_invalid_branch_returns_error_code(self) -> None:
        with patch("pocketsync.main.output.print") as mock_print:
            code = main(["-b", "../invalid"])
        self.assertEqual(code, 1)
        mock_print.assert_called_once()

    def test_main_config_error_propagates_code(self) -> None:
        fake_err = Error(code=1, reason="Не является Git-репозиторием")
        with (
            patch("pocketsync.main.load_config", return_value=fake_err),
            patch("pocketsync.main.output.print") as mock_print,
        ):
            code = main(["/invalid/path"])
        self.assertEqual(code, 1)
        mock_print.assert_called_once_with("Не является Git-репозиторием")

    def test_main_success_runs_cli_app(self) -> None:
        fake_cfg = AppConfig(
            repo_path=Path("/repo"),
            git_dir=Path("/repo/.git"),
            config_path=Path("/repo/.git/pocketsync.json"),
            bundle_dir=Path("/usb/bundles"),
            repository_tag="HP_Lab",
        )
        mock_app_instance = MagicMock()
        with (
            patch("pocketsync.main.load_config", return_value=fake_cfg),
            patch("pocketsync.main.AppController") as mock_ctrl_cls,
            patch("pocketsync.main.build_ui", return_value="fake_menu") as mock_build_ui,
            patch("pocketsync.main.CLIApp", return_value=mock_app_instance) as mock_cli_cls,
        ):
            code = main(["/repo", "-b", "main"])

        self.assertEqual(code, 0)
        mock_ctrl_cls.assert_called_once()
        mock_build_ui.assert_called_once_with(mock_ctrl_cls.return_value)
        mock_cli_cls.assert_called_once()
        mock_app_instance.run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
