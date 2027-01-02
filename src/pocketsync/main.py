import argparse
from pathlib import Path

from menucraft import CLIApp, output

from pocketsync import __version__ as app_version
from pocketsync.config import load_config, is_valid_git_ref
from pocketsync.context import AppContext
from pocketsync.error import Error
from pocketsync.git_engine import GitRepository
from pocketsync.view import build_ui


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Разбирает аргументы командной строки."""
    parser = argparse.ArgumentParser(
        prog="pocketsync",
        description="Оффлайн-синхронизация Git-репозиториев через .bundle файлы на внешнем носителе.",
    )
    parser.add_argument(
        "repo_path",
        nargs="?",
        default=".",
        type=Path,
        help="Путь к локальному Git-репозиторию (по умолчанию: текущий каталог).",
    )
    parser.add_argument(
        "-b", "--branch",
        default="master",
        help="Имя синхронизируемой ветки (по умолчанию: master).",
    )
    parser.add_argument(
        "-v", "--version",
        action="version",
        version=f"%(prog)s {app_version}",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Точка входа приложения."""
    args = parse_args(argv)
    cfg = load_config(args.repo_path)

    if isinstance(cfg, Error):
        output.print(cfg.reason)
        return cfg.code

    if not is_valid_git_ref(args.branch):
        output.print(
            f"Некорректное название ветки '{args.branch}'.\n"
            "Используйте только латинские буквы, цифры, '-', '_', '.', '/' (не начиная с '-')."
        )
        return 1

    repo = GitRepository(
        repo_path=cfg.repo_path,
        bundle_dir=cfg.bundle_dir,
        repository_tag=cfg.repository_tag,
        target_branch=args.branch
    )

    title = f"PocketSync v{app_version} | Узел: {repo.repository_tag} | Ветка: {repo.target_branch}"

    ctx = AppContext(repo)
    menu_bar = build_ui(ctx)

    app = CLIApp(title, menu_bar)
    app.run()

    return 0
