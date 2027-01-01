import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from pocketsync.error import Error
from pocketsync.git_engine import (
    BundleApplyResult,
    BundleCreateResult,
    GitRepository,
)


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(path: Path) -> None:
    _git(path, "init", "-b", "master")
    _git(path, "config", "user.name", "Tester")
    _git(path, "config", "user.email", "tester@example.com")


def _commit(path: Path, filename: str, content: str, ts: int) -> str:
    (path / filename).write_text(content, encoding="utf-8")
    _git(path, "add", filename)
    env = os.environ.copy()
    env["GIT_AUTHOR_DATE"] = f"{ts} +0000"
    env["GIT_COMMITTER_DATE"] = f"{ts} +0000"
    _git(path, "commit", "-m", f"add {filename}", env=env)
    return _git(path, "rev-parse", "HEAD")


class TestGitEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.usb_dir = self.root / "usb"
        self.usb_dir.mkdir()

        self.node_a_dir = self.root / "node_a"
        self.node_a_dir.mkdir()
        _init_repo(self.node_a_dir)

        self.engine_a = GitRepository(
            repo_path=self.node_a_dir,
            bundle_dir=self.usb_dir,
            repository_tag="node_a",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_dirty_branch_and_wrong_branch_blocked(self) -> None:
        _commit(self.node_a_dir, "f1.txt", "1", 1700000100)
        (self.node_a_dir / "untracked.txt").write_text("x", encoding="utf-8")

        res = self.engine_a.create_bundle()
        self.assertIsInstance(res, Error)

        (self.node_a_dir / "untracked.txt").unlink()
        _git(self.node_a_dir, "checkout", "-b", "feature")
        res2 = self.engine_a.create_bundle()
        self.assertIsInstance(res2, Error)

    def test_full_and_incremental_bundle_sync_between_nodes(self) -> None:
        c0 = _commit(self.node_a_dir, "init.txt", "v0", 1700000500)
        c1 = _commit(self.node_a_dir, "f1.txt", "v1", 1700001000)
        c2 = _commit(self.node_a_dir, "f2.txt", "v2", 1700002000)
        _git(self.node_a_dir, "tag", "-a", "annot_tag", "-m", "v1", c1)

        # 1. Создаём полный пакет на узле A
        full_res = self.engine_a.create_bundle(full=True)
        self.assertIsInstance(full_res, BundleCreateResult)
        self.assertTrue(full_res.is_full)
        self.assertIn("node_a", full_res.tags_included)
        self.assertIn("annot_tag", full_res.tags_included)

        # 2. Разворачиваем узел B из полного пакета
        node_b_dir = self.root / "node_b"
        _git(self.root, "clone", str(full_res.bundle_path), str(node_b_dir))
        _git(node_b_dir, "config", "user.name", "Tester")
        _git(node_b_dir, "config", "user.email", "tester@example.com")
        _git(node_b_dir, "remote", "remove", "origin")

        engine_b = GitRepository(
            repo_path=node_b_dir,
            bundle_dir=self.usb_dir,
            repository_tag="node_b",
        )

        # 3. На узле B делаем два новых коммита и создаём инкрементальный бандл
        c3 = _commit(node_b_dir, "f3.txt", "v3", 1700003000)
        c4 = _commit(node_b_dir, "f4.txt", "v4", 1700004000)
        inc_res = engine_b.create_bundle(full=False)
        self.assertIsInstance(inc_res, BundleCreateResult)
        self.assertFalse(inc_res.is_full)

        # 4. Применяем инкрементальный бандл на узле A
        apply_res = self.engine_a.apply_bundle(inc_res.bundle_path)
        self.assertIsInstance(apply_res, BundleApplyResult)
        self.assertTrue(apply_res.branch_updated)
        self.assertEqual(self.engine_a.resolve_commit_hash("master"), c4)
        self.assertEqual(self.engine_a.resolve_commit_hash("node_a"), c4)
        self.assertEqual(self.engine_a.resolve_commit_hash("node_b"), c4)

        # 5. Повторное применение старого полного бандла не должно откатывать теги назад
        stale_apply = self.engine_a.apply_bundle(full_res.bundle_path)
        self.assertIsInstance(stale_apply, BundleApplyResult)
        self.assertFalse(stale_apply.branch_updated)
        self.assertEqual(self.engine_a.resolve_commit_hash("node_a"), c4)
        self.assertIn("node_a", stale_apply.skipped_tags)

    def test_incremental_falls_back_to_full_when_oldest_tag_on_root(self) -> None:
        c_root = _commit(self.node_a_dir, "root.txt", "root", 1700001000)
        c_next = _commit(self.node_a_dir, "next.txt", "next", 1700002000)
        _git(self.node_a_dir, "tag", "root_tag", c_root)

        res = self.engine_a.create_bundle(full=False)
        self.assertIsInstance(res, BundleCreateResult)
        self.assertTrue(res.is_full)
        self.assertIn("root_tag", res.tags_included)
        self.assertIn("node_a", res.tags_included)

        # Проверяем, что из этого пакета можно развернуть репозиторий с нуля
        clone_dir = self.root / "from_fallback"
        _git(self.root, "clone", str(res.bundle_path), str(clone_dir))
        self.assertEqual(_git(clone_dir, "rev-parse", "HEAD"), c_next)

    def test_verify_missing_or_corrupt_bundle(self) -> None:
        _commit(self.node_a_dir, "f1.txt", "1", 1700000100)
        missing = self.usb_dir / "absent.bundle"
        self.assertIsInstance(self.engine_a.verify_bundle(missing), Error)

        bad = self.usb_dir / "bad.bundle"
        bad.write_text("not a git bundle", encoding="utf-8")
        self.assertIsInstance(self.engine_a.apply_bundle(bad), Error)

    def test_diverged_history_rejected(self) -> None:
        c1 = _commit(self.node_a_dir, "f1.txt", "1", 1700000100)
        full_res = self.engine_a.create_bundle(full=True)
        assert isinstance(full_res, BundleCreateResult)

        node_b_dir = self.root / "node_b"
        _git(self.root, "clone", str(full_res.bundle_path), str(node_b_dir))
        _git(node_b_dir, "config", "user.name", "Tester")
        _git(node_b_dir, "config", "user.email", "tester@example.com")
        _git(node_b_dir, "remote", "remove", "origin")

        # Расходящиеся коммиты на A и B
        _commit(self.node_a_dir, "a.txt", "a", 1700000200)
        _commit(node_b_dir, "b.txt", "b", 1700000300)

        engine_b = GitRepository(
            repo_path=node_b_dir,
            bundle_dir=self.usb_dir,
            repository_tag="node_b",
        )
        b_bundle = engine_b.create_bundle(full=False)
        assert isinstance(b_bundle, BundleCreateResult)

        err = self.engine_a.apply_bundle(b_bundle.bundle_path)
        self.assertIsInstance(err, Error)


if __name__ == "__main__":
    unittest.main()
