import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import install
import tool


class ToolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="tool test ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.big = self.root / "original.png"
        self.small = self.root / "preview.png"

    def run_tool(self, *args):
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return tool.main(list(map(str, args)))

    def test_installer_preserves_unmanaged_directory(self):
        existing = self.root / "tool.py"
        existing.write_text("original")
        with (
            patch.object(install.shutil, "which", return_value="uv"),
            self.assertRaises(SystemExit),
        ):
            install.install(self.root)
        self.assertEqual(existing.read_text(), "original")
        self.assertFalse((self.root / ".device-setup").exists())

    def test_preview(self):
        Image.new("RGBA", (90, 45), (255, 0, 0, 128)).save(self.big)
        original = self.big.read_bytes()
        self.run_tool("image-preview", self.big, self.small, "--size", 40)
        self.assertEqual(self.big.read_bytes(), original)
        with Image.open(self.small) as preview:
            self.assertEqual(preview.size, (40, 20))
            self.assertEqual(preview.getpixel((0, 0)), (255, 0, 0, 128))

    def test_no_overwrite_or_upscale(self):
        Image.new("RGB", (4, 8)).save(self.big)
        self.run_tool("image-preview", self.big, self.small)
        with Image.open(self.small) as img:
            self.assertEqual(img.size, (4, 8))
        for args in (
            (self.big, self.small),
            (self.big, self.big),
            (self.big, self.root / "bad.jpg"),
            (self.big, "bad.png", "--size", 0),
        ):
            with self.assertRaises(SystemExit):
                self.run_tool("image-preview", *args)

    def test_filter(self):
        items = [{"app": "Editor.exe", "pid": 7}, {"app": "Editor", "pid": 8}]
        self.assertEqual(tool.matching(items, "EDITOR", 7), items[:1])
        self.assertEqual(tool.matching(items, "Other"), [])

    def test_no_capture_for_unknown_window(self):
        with (
            patch.object(tool, "windows", return_value=[]),
            self.assertRaises(ValueError),
        ):
            self.run_tool("window-screenshot", 999, self.big)
        self.assertFalse(self.big.exists())

    def test_simulator(self):
        def fake(command, **kwargs):
            self.assertEqual(
                command[:5], ["xcrun", "simctl", "io", "booted", "screenshot"]
            )
            Image.new("RGB", (100, 200)).save(command[-1])

        with (
            patch.object(tool.sys, "platform", "darwin"),
            patch.object(tool.subprocess, "run", fake),
        ):
            self.run_tool(
                "ios-screenshot",
                "booted",
                self.big,
                "--preview",
                self.small,
                "--size",
                50,
            )
        with Image.open(self.small) as img:
            self.assertEqual(img.size, (25, 50))
        with Image.open(self.big) as img:
            self.assertEqual(img.size, (100, 200))

    def test_windows_capture(self):
        with (
            patch.object(tool.sys, "platform", "win32"),
            patch.object(tool, "windows", return_value=[{"id": 123}]),
            patch(
                "PIL.ImageGrab.grab", return_value=Image.new("RGB", (40, 20))
            ) as grab,
        ):
            self.run_tool("window-screenshot", "123", self.big)
            grab.assert_called_once_with(window=123)
            with self.assertRaises(ValueError):
                self.run_tool("ios-screenshot", "booted", self.small)

    def test_cargo_scoped_wrapper(self):
        for env, expected in (
            ({}, "cache"),
            ({"RUSTC_WRAPPER": "custom"}, "custom"),
            ({"CARGO_BUILD_RUSTC_WRAPPER": "existing"}, None),
        ):
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(tool.shutil, "which", return_value="cache"),
                patch.object(tool.subprocess, "call", return_value=7) as run,
            ):
                self.assertEqual(self.run_tool("cargo", "test", "--offline"), 7)
                self.assertEqual(run.call_args.args[0], ["cargo", "test", "--offline"])
                self.assertEqual(
                    run.call_args.kwargs["env"].get("RUSTC_WRAPPER"), expected
                )
                self.assertEqual(dict(os.environ), env)


if __name__ == "__main__":
    unittest.main()
