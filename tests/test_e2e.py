import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pocketsync.main import main


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return res.stdout.strip()


def _init_repo(repo_dir: Path, bundle_dir: Path, tag: str) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "master")
    _git(repo_dir, "config", "user.name", "Test User")
    _git(repo_dir, "config", "user.email", "test@example.com")

    cfg_path = repo_dir / ".git" / "pocketsync.json"
    cfg_path.write_text(
        json.dumps({"bundle_dir": str(bundle_dir), "repository_tag": tag}),
        encoding="utf-8",
    )


def _run_cli_session(repo_path: Path, inputs: list[str]) -> tuple[int, str]:
    """Запускает сессию CLI с заданной последовательностью нажатий клавиш и перехватывает вывод."""
    buf = io.StringIO()
    with (
        patch("builtins.input", side_effect=inputs),
        redirect_stdout(buf),
    ):
        code = main([str(repo_path)])
    return code, buf.getvalue()


class TestEndToEndSync(unittest.TestCase):
    def test_full_offline_sync_cycle_between_two_repos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usb_dir = root / "usb"
            usb_dir.mkdir()
            repo_a = root / "pc_alpha"
            repo_b = root / "pc_beta"

            # 1. Инициализируем PC_Alpha с базовым коммитом и клонируем в PC_Beta
            _init_repo(repo_a, usb_dir, "PC_Alpha")
            (repo_a / "readme.txt").write_text("v1\n", encoding="utf-8")
            _git(repo_a, "add", ".")
            _git(repo_a, "commit", "-m", "Initial commit")

            _git(root, "clone", str(repo_a), str(repo_b))
            (repo_b / ".git" / "pocketsync.json").write_text(
                json.dumps({"bundle_dir": str(usb_dir), "repository_tag": "PC_Beta"}),
                encoding="utf-8",
            )
            _git(repo_b, "config", "user.name", "Test User")
            _git(repo_b, "config", "user.email", "test@example.com")

            # 2. Делаем новый коммит на PC_Alpha и экспортируем через меню:
            #    [3] Экспорт изменений -> 'y' (подтвердить) -> '' (пауза) -> '' (выход)
            (repo_a / "feature.py").write_text("print('sync')\n", encoding="utf-8")
            _git(repo_a, "add", ".")
            _git(repo_a, "commit", "-m", "Add feature")
            expected_head = _git(repo_a, "rev-parse", "HEAD")

            with patch("builtins.input", side_effect=["3", "y", "", ""]):
                code_a = main([str(repo_a)])
            self.assertEqual(code_a, 0)
            self.assertEqual(len(list(usb_dir.glob("*.bundle"))), 1)

            # 3. Импортируем бандл на PC_Beta через меню:
            #    [2] Подменю импорта -> [1] Первый бандл -> 'y' -> '' (пауза) -> '' (назад) -> '' (выход)
            with patch("builtins.input", side_effect=["2", "1", "y", "", "", ""]):
                code_b = main([str(repo_b)])
            self.assertEqual(code_b, 0)

            # 4. Проверяем, что PC_Beta получила коммит и обновила теги обеих машин
            actual_head = _git(repo_b, "rev-parse", "HEAD")
            self.assertEqual(actual_head, expected_head)
            self.assertEqual(_git(repo_b, "rev-parse", "refs/tags/PC_Alpha"), expected_head)
            self.assertEqual(_git(repo_b, "rev-parse", "refs/tags/PC_Beta"), expected_head)


class TestMenuEndToEndScenarios(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.usb_dir = self.root / "usb"
        self.usb_dir.mkdir()

        self.repo_a = self.root / "pc_alpha"
        self.repo_b = self.root / "pc_beta"
        self.repo_a.mkdir()

        _git(self.repo_a, "init", "-b", "master")
        _git(self.repo_a, "config", "user.name", "Tester")
        _git(self.repo_a, "config", "user.email", "tester@example.com")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write_config(self, repo: Path, tag: str) -> None:
        (repo / ".git" / "pocketsync.json").write_text(
            json.dumps({"bundle_dir": str(self.usb_dir), "repository_tag": tag}),
            encoding="utf-8",
        )

    def test_01_first_run_creates_template_and_exits(self) -> None:
        code, out = _run_cli_session(self.repo_a, [])
        self.assertEqual(code, 0)
        self.assertIn("Создан шаблонный файл конфигурации", out)
        self.assertTrue((self.repo_a / ".git" / "pocketsync.json").is_file())

    def test_02_blocked_state_dirty_worktree_and_wrong_branch(self) -> None:
        self._write_config(self.repo_a, "PC_Alpha")
        (self.repo_a / "base.txt").write_text("v1\n", encoding="utf-8")
        _git(self.repo_a, "add", ".")
        _git(self.repo_a, "commit", "-m", "Init")

        # Делаем рабочий каталог «грязным»
        dirty_file = self.repo_a / "untracked.tmp"
        dirty_file.write_text("dirty", encoding="utf-8")

        # Пытаемся выбрать заблокированный [3] Экспорт -> [1] Статус -> пауза -> выход
        code, out = _run_cli_session(self.repo_a, ["3", "", "1", "", ""])
        self.assertEqual(code, 0)
        self.assertIn("незафиксированные изменения", out)
        self.assertEqual(list(self.usb_dir.glob("*.bundle")), [])

        # Убираем мусор, но переключаемся на ветку dev
        dirty_file.unlink()
        _git(self.repo_a, "checkout", "-b", "dev")

        code, out = _run_cli_session(self.repo_a, ["1", "", ""])
        self.assertEqual(code, 0)
        self.assertIn("Текущая ветка 'dev'", out)

    def test_03_full_menu_walkthrough_export_import_and_divergence(self) -> None:
        self._write_config(self.repo_a, "PC_Alpha")
        (self.repo_a / "app.py").write_text("v = 1\n", encoding="utf-8")
        _git(self.repo_a, "add", ".")
        _git(self.repo_a, "commit", "-m", "v1")

        # Клонируем PC_Beta до появления новых коммитов
        _git(self.root, "clone", str(self.repo_a), str(self.repo_b))
        self._write_config(self.repo_b, "PC_Beta")
        _git(self.repo_b, "config", "user.name", "Tester")
        _git(self.repo_b, "config", "user.email", "tester@example.com")

        # 1. На PC_Alpha заходим в пустое подменю импорта [2] -> назад '' ->
        #    [3] Экспорт -> отмена '' -> [4] Полный экспорт -> 'y' -> пауза '' -> выход ''
        code_a, out_a = _run_cli_session(self.repo_a, ["2", "", "3", "", "4", "y", "", ""])
        self.assertEqual(code_a, 0)
        self.assertIn("нет доступных .bundle файлов", out_a)
        self.assertIn("Полный (вся история)", out_a)

        # 2. Делаем второй коммит на PC_Alpha и выгружаем инкрементальный бандл [3] -> 'y'
        (self.repo_a / "app.py").write_text("v = 2\n", encoding="utf-8")
        _git(self.repo_a, "add", ".")
        _git(self.repo_a, "commit", "-m", "v2")
        expected_head = _git(self.repo_a, "rev-parse", "HEAD")

        code_a2, out_a2 = _run_cli_session(self.repo_a, ["3", "y", "", ""])
        self.assertEqual(code_a2, 0)
        self.assertIn("Инкрементальный", out_a2)

        # 3. На PC_Beta открываем [2] Импорт -> выбираем самый свежий пакет [1] -> 'y' -> пауза ->
        #    назад -> [1] Статус -> пауза -> выход
        code_b, out_b = _run_cli_session(self.repo_b, ["2", "1", "y", "", "", "1", "", ""])
        self.assertEqual(code_b, 0)
        self.assertIn("Синхронизация завершена", out_b)
        self.assertEqual(_git(self.repo_b, "rev-parse", "HEAD"), expected_head)
        self.assertEqual(_git(self.repo_b, "rev-parse", "refs/tags/PC_Alpha"), expected_head)

        # 4. Проверяем защиту от расхождения истории (diverged branch):
        #    делаем локальный коммит на PC_Beta и ещё один отдельный коммит на PC_Alpha
        (self.repo_b / "conflict_b.txt").write_text("B\n", encoding="utf-8")
        _git(self.repo_b, "add", ".")
        _git(self.repo_b, "commit", "-m", "Local B")

        (self.repo_a / "conflict_a.txt").write_text("A\n", encoding="utf-8")
        _git(self.repo_a, "add", ".")
        _git(self.repo_a, "commit", "-m", "Local A")
        _run_cli_session(self.repo_a, ["3", "y", "", ""])

        # Пытаемся применить бандл от A поверх разошедшейся ветки B
        code_div, out_div = _run_cli_session(self.repo_b, ["2", "1", "y", "", "", ""])
        self.assertEqual(code_div, 0)
        self.assertIn("расхождение истории", out_div)


if __name__ == "__main__":
    unittest.main()
