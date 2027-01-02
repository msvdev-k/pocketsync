import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
ENTRY_POINT = ROOT_DIR / "src" / "pocketsync" / "__main__.py"
SRC_DIR = ROOT_DIR / "src"
DIST_DIR = ROOT_DIR / "dist"
BUILD_DIR = ROOT_DIR / "build"


def clean_artifacts() -> str | None:
    """Удаляет временные каталоги прошлых сборок. Возвращает текст ошибки при сбое."""
    try:
        for path in (DIST_DIR, BUILD_DIR):
            if path.exists():
                shutil.rmtree(path)

        spec_file = ROOT_DIR / "pocketsync.spec"
        if spec_file.exists():
            spec_file.unlink()

    except OSError as e:
        return f"Не удалось очистить каталоги прошлой сборки (возможно, файл занят процессом):\n  {e}"
    return None


def build() -> int:
    """Запускает сборку одного исполняемого файла через PyInstaller."""
    if importlib.util.find_spec("PyInstaller") is None:
        print(
            "Ошибка: модуль PyInstaller не установлен в текущем окружении.\n"
            "Установите его командой: pip install pyinstaller",
            file=sys.stderr,
        )
        return 1

    if not ENTRY_POINT.is_file():
        print(f"Ошибка: точка входа не найдена: {ENTRY_POINT}", file=sys.stderr)
        return 1

    clean_err = clean_artifacts()
    if clean_err is not None:
        print(f"Ошибка: {clean_err}", file=sys.stderr)
        return 1

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--console",
        "--name",
        "pocketsync",
        "--paths",
        str(SRC_DIR),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(BUILD_DIR),
        str(ENTRY_POINT),
    ]

    print("Запуск сборки:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=ROOT_DIR, check=False)
    if res.returncode != 0:
        print("Сборка завершилась с ошибкой.", file=sys.stderr)
        return res.returncode

    exe_name = "pocketsync.exe" if sys.platform == "win32" else "pocketsync"
    output_bin = DIST_DIR / exe_name
    if not output_bin.is_file():
        print(f"Ошибка: сборка завершилась, но файл не найден: {output_bin}", file=sys.stderr)
        return 1

    print(f"\n[OK] Исполняемый файл готов: {output_bin}")
    return 0


if __name__ == "__main__":
    sys.exit(build())
