"""Install a private copy independent of the lifetime of a Git worktree."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
DEST = Path.home() / ".local" / "share" / "codex-tools"


def install(dest):
    if sys.platform not in ("darwin", "win32"):
        raise SystemExit("Supported platforms: macOS, Windows")
    if not shutil.which("uv"):
        raise SystemExit("Install uv first (see docs/codex-tools.md)")
    marker = dest / ".device-setup"
    if dest.exists() and not marker.is_file() and any(dest.iterdir()):
        raise SystemExit(f"Unmanaged directory: {dest}")
    dest.mkdir(parents=True, exist_ok=True)
    marker.touch()
    win = sys.platform == "win32"
    launcher = "codex-tools.cmd" if win else "codex-tools"
    python = dest / ".venv" / ("Scripts/python.exe" if win else "bin/python")
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(dest / ".venv")}
    env.pop("VIRTUAL_ENV", None)
    sync = ["uv", "sync", "--frozen", "--no-build", "--python", "3.12"]
    with tempfile.TemporaryDirectory(dir=dest) as stage:
        stage = Path(stage)
        for name in ("tool.py", launcher):
            shutil.copy2(SOURCE / name, stage / name)
        if not win:
            subprocess.run(
                ["swiftc", SOURCE / "mac-windows.swift", "-o", stage / "mac-windows"],
                check=True,
            )
        offline = subprocess.run(
            [*sync, "--offline"],
            cwd=SOURCE,
            env=env,
            check=False,
            stderr=subprocess.PIPE,
        )
        if offline.returncode:
            if os.environ.get("UV_OFFLINE") == "1":
                sys.stderr.buffer.write(offline.stderr)
                raise SystemExit(offline.returncode)
            print(
                "Offline sync unavailable. Retrying with the configured package index."
            )
            subprocess.run(sync, cwd=SOURCE, env=env, check=True)
        subprocess.run([python, "-I", stage / "tool.py", "doctor"], check=True)
        for path in stage.iterdir():
            path.replace(dest / path.name)
    print(f"Installed {dest / launcher}")


if __name__ == "__main__":
    install(DEST)
