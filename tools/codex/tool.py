"""Small reusable tools for Codex. No project imports or global environment changes."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent


def win32_windows():
    import ctypes as ct
    from ctypes import wintypes as wt

    import psutil

    user = ct.WinDLL("user32", use_last_error=True)
    user.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    items = []

    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(handle, _):
        hwnd = wt.HWND(handle)
        if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
            return True
        pid, rect = wt.DWORD(), wt.RECT()
        if not user.GetWindowThreadProcessId(hwnd, ct.byref(pid)):
            return True
        if not user.GetWindowRect(hwnd, ct.byref(rect)):
            return True
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width > 0 and height > 0:
            try:
                app = psutil.Process(pid.value).name()
            except psutil.Error:
                app = ""
            items.append(
                {
                    "id": handle,
                    "pid": pid.value,
                    "app": app,
                    "x": rect.left,
                    "y": rect.top,
                    "width": width,
                    "height": height,
                }
            )
        return True

    if not user.EnumWindows(visit, 0):
        raise ct.WinError(ct.get_last_error())
    return items


def windows():
    if sys.platform == "win32":
        return win32_windows()
    return json.loads(subprocess.check_output([ROOT / "mac-windows"], timeout=10))


def matching(items, app=None, pid=None):
    return [
        w
        for w in items
        if (pid is None or pid == w["pid"])
        and (not app or app.casefold() in w["app"].casefold())
    ]


def save_png(image, path):
    with path.open("xb") as out:
        try:
            image.save(out, format="PNG")
        except Exception:
            out.close()
            path.unlink(missing_ok=True)
            raise
    print(path)


def preview(source, output, size):
    with Image.open(source) as image:
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        image.thumbnail((size, size), Image.Resampling.LANCZOS)
        save_png(ImageOps.exif_transpose(image), output)


def screenshot(args):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "shot.png"
        if args.command == "ios-screenshot":
            if sys.platform != "darwin":
                raise ValueError("iOS Simulator requires macOS")
            subprocess.run(
                ["xcrun", "simctl", "io", args.udid, "screenshot", "--type=png", path],
                timeout=45,
                check=True,
            )
        else:
            if not any(w["id"] == args.id for w in windows()):
                raise ValueError("Window is not visible. Run window-info again.")
            if sys.platform == "win32":
                from PIL import ImageGrab

                with ImageGrab.grab(window=args.id) as shot:
                    shot.save(path)
            else:
                subprocess.run(
                    ["screencapture", "-x", "-o", "-l", str(args.id), path],
                    timeout=15,
                    check=True,
                )
        with Image.open(path) as shot:
            save_png(shot, args.output)
        if args.preview:
            preview(args.output, args.preview, args.size)


def cargo(args):
    env = os.environ.copy()
    cache = shutil.which("sccache")
    if cache and "RUSTC_WRAPPER" not in env and "CARGO_BUILD_RUSTC_WRAPPER" not in env:
        env["RUSTC_WRAPPER"] = cache
    return subprocess.call(["cargo", *args], env=env)


def doctor():
    from importlib.metadata import version

    import aioquic
    import certifi
    import curl_cffi
    import requests

    if sys.platform == "win32":
        import psutil
    print(
        json.dumps(
            {
                "psutil": psutil.__version__ if sys.platform == "win32" else None,
                "python": sys.executable,
                "pillow": Image.__version__,
                "numpy": version("numpy"),
                "matplotlib": version("matplotlib"),
                "fonttools": version("fonttools"),
                "aioquic": aioquic.__version__,
                "curl_cffi": curl_cffi.__version__,
                "requests": requests.__version__,
                "certifi": certifi.__version__,
                "sccache": shutil.which("sccache"),
            },
            indent=2,
        )
    )


def positive(text):
    number = int(text)
    if number <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def main(argv):
    if argv[:1] == ["cargo"]:
        return cargo(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("doctor", help="check the Python environment and locate sccache")
    subs.add_parser("cargo", help="run Cargo with sccache when available")
    info = subs.add_parser("window-info", help="list visible windows as JSON")
    info.add_argument("--app")
    info.add_argument("--pid", type=positive)
    for name in ("image-preview", "window-screenshot", "ios-screenshot"):
        cmd = subs.add_parser(name)
        if name == "image-preview":
            cmd.add_argument("source", type=Path)
        else:
            cmd.add_argument("--preview", type=Path, help="also save a smaller PNG")
            if name == "window-screenshot":
                cmd.add_argument("id", type=positive)
            else:
                cmd.add_argument("udid", help="simulator UDID or booted")
        cmd.add_argument("output", type=Path)
        cmd.add_argument(
            "--size", type=positive, default=1280, help="longest preview edge"
        )
    args = parser.parse_args(argv)
    if args.command == "doctor":
        return doctor()
    if args.command == "window-info":
        print(json.dumps(matching(windows(), args.app, args.pid), indent=2))
        return
    paths = [args.output]
    if getattr(args, "preview", None):
        paths.append(args.preview)
    if len({p.resolve() for p in paths}) != len(paths):
        parser.error("Use separate paths for screenshot and preview")
    for path in paths:
        if path.suffix.lower() != ".png" or path.exists() or not path.parent.is_dir():
            parser.error(f"Expected a new .png file in an existing directory: {path}")
    if args.command == "image-preview":
        preview(args.source, args.output, args.size)
    else:
        screenshot(args)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
