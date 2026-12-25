"""Pack the offline control and the Windows Python runtime into app.zip."""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

DESKTOP = Path(__file__).resolve().parent
ROOT = DESKTOP.parent
EMBED = Path("/tmp/pyembed/python-embed.zip")
OUT = DESKTOP / "app.zip"

CHECKER = (
    "control.py",
    "config.py",
    "sandbox.py",
    "debugger.py",
    "debug_child.py",
    "http_security.py",
    "auth.py",
    "runner.py",
    "safety.py",
    "syntax.py",
    "models.py",
    "mailer.py",
)
WEB = ("control.html", "control.js", "editor.js", "debugger.js", "debugger.css", "python-tools.js", "editor.css", "style.css", "storage.js", "theme.js", "student-auth.js", "favicon.svg", "icons.svg")


def main() -> None:
    if not EMBED.is_file():
        raise SystemExit("missing " + str(EMBED))
    stage = DESKTOP / ".pack"
    if stage.exists():
        shutil.rmtree(stage)
    python_dir = stage / "python"
    app = stage / "app"
    python_dir.mkdir(parents=True)
    with zipfile.ZipFile(EMBED) as archive:
        archive.extractall(python_dir)
    (app / "checker").mkdir(parents=True)
    (app / "data" / "control").mkdir(parents=True)
    (app / "web").mkdir(parents=True)
    shutil.copy2(DESKTOP / "offline_server.py", app / "offline_server.py")
    token = ROOT / "secrets" / "report_token"
    if token.is_file() and token.read_text(encoding="utf-8").strip():
        shutil.copy2(token, app / "report_token")
        print("report_token packed")
    else:
        print("report_token missing, offline copy will stay on the desktop")
    for name in CHECKER:
        shutil.copy2(ROOT / "checker" / name, app / "checker" / name)
    for path in (ROOT / "data" / "control").glob("*.txt"):
        shutil.copy2(path, app / "data" / "control" / path.name)
    for name in WEB:
        shutil.copy2(ROOT / "web" / name, app / "web" / name)
    shutil.copytree(ROOT / "web" / "vendor", app / "web" / "vendor")
    if OUT.exists():
        OUT.unlink()
    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in stage.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(stage).as_posix())
    shutil.rmtree(stage)
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
