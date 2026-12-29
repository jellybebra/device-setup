#!/usr/bin/env python3
"""Install and verify host-command for Antigravity on macOS."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "configs/antigravity/host-command"
sys.path.insert(0, str(SOURCE))
from check import McpClient


def write_atomic(path, text):
    previous = path.read_bytes() if path.exists() else None
    updated = text.encode("utf-8")
    if previous == updated:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_bytes(updated)
        temporary.chmod(0o600)
        current = path.read_bytes() if path.exists() else None
        if current != previous:
            raise RuntimeError(f"Configuration changed during setup: {path}")
        if previous is not None:
            backup = path.with_name(path.name + "." + uuid.uuid4().hex + ".bak")
            backup.write_bytes(previous)
            backup.chmod(0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def install(config_dir, install_dir, node):
    config_path = config_dir / "mcp_config.json"
    original = config_path.read_text() if config_path.exists() else ""
    config = json.loads(original) if original.strip() else {}
    node = shutil.which(node)
    if not node:
        raise RuntimeError("Node.js 18+ is required")
    major = int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"], text=True))
    if major < 18:
        raise RuntimeError("Node.js 18+ is required")
    subprocess.run([node, "--check", str(SOURCE / "server.mjs")], check=True)
    blocks = re.findall(r"<!-- antigravity-macos:start -->\s*(.*?)\s*<!-- antigravity-macos:end -->", (ROOT / "ANTIGRAVITY.md").read_text(), re.S)
    if len(blocks) != 1:
        raise RuntimeError("Expected one Antigravity macOS instruction block in ANTIGRAVITY.md")
    source = (SOURCE / "server.mjs").read_bytes()
    runtime = install_dir / ("host-command-" + hashlib.sha256(source).hexdigest()[:12])
    runtime.mkdir(parents=True, exist_ok=True)
    installed = runtime / "server.mjs"
    if installed.exists() and installed.read_bytes() != source:
        raise RuntimeError(f"Installed runtime has been modified: {installed}")
    if not installed.exists():
        installed.write_bytes(source)
    server = config.setdefault("mcpServers", {}).setdefault("host-command", {})
    server.update(command=node, args=[str(installed)], disabled=False, enabledTools=["run_command"])
    for key in ("disabledTools", "url", "serverUrl"):
        server.pop(key, None)
    env = server.setdefault("env", {})
    env.pop("HOST_COMMAND_PYTHON", None)
    env.update(SERVER_NAME="host-command", SHELL_EXECUTABLE="/bin/zsh", SHELL_ARGS='["-lc"]', MAX_OUTPUT_BYTES="1048576")
    current = config_path.read_text() if config_path.exists() else ""
    if current != original:
        raise RuntimeError("MCP configuration changed during setup; retry installation")
    write_atomic(config_path, json.dumps(config, ensure_ascii=False, indent=2) + "\n")
    rule = '---\ntrigger: always_on\ndescription: "macOS commands through host-command MCP"\n---\n\n' + blocks[0].strip() + "\n"
    write_atomic(config_dir / "rules/macos-local-server.md", rule)
    print(f"Installed host-command to {runtime}")


def check(config_path):
    server = json.loads(config_path.read_text())["mcpServers"]["host-command"]
    assert not server.get("disabled", False)
    assert "run_command" in server.get("enabledTools", ["run_command"])
    assert "run_command" not in server.get("disabledTools", [])
    with tempfile.TemporaryDirectory(prefix="antigravity-mcp-check-") as directory:
        cwd = Path(directory)
        client = McpClient(server)
        try:
            initialized = client.request("initialize", {
                "protocolVersion": "2025-11-25", "capabilities": {},
                "clientInfo": {"name": "device-setup-macos-check", "version": "1"},
            })
            client.process.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            client.process.stdin.flush()
            tools = client.request("tools/list", {})
            assert [tool["name"] for tool in tools["tools"]] == ["run_command"]
            for command, expected in [("printf '%s' $((6 * 7))", "42"), ("printf '%s' 'Проверка UTF-8'", "Проверка UTF-8")]:
                result, output = client.call(command, cwd)
                assert not result.get("isError") and output["exitCode"] == 0, output
                assert output["stdout"] == expected, output
            result, output = client.call("pwd -P", cwd)
            assert not result.get("isError") and Path(output["stdout"].strip()).resolve() == cwd.resolve(), output
            result, output = client.call("printf 'expected-error' >&2; exit 7", cwd)
            assert result["isError"] and output["exitCode"] == 7 and output["stderr"] == "expected-error", output
            marker = cwd / "background-result.txt"
            command = "exec > /dev/null 2>&1; sleep 2; printf background-ok > " + shlex.quote(str(marker))
            result, output = client.call(command, cwd, daemon=True, wait=500)
            assert not result.get("isError") and output["status"] == "running", output
        finally:
            client.close()
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert marker.read_text() == "background-ok", "Background command stopped with MCP"
    print(json.dumps({"server": initialized["serverInfo"], "arithmetic": 42, "utf8": "ok", "workingDirectory": "ok", "exitCode": "ok", "backgroundAfterDisconnect": "ok"}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["install", "check"], default="check")
    parser.add_argument("--config-directory", type=Path, default=Path.home() / ".gemini/config")
    parser.add_argument("--install-directory", type=Path, default=Path.home() / "Library/Application Support/AntigravityMCP")
    parser.add_argument("--node", default="node")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("This setup requires macOS. On Windows use setup-antigravity-mcp.ps1.")
    config_dir = args.config_directory.expanduser().resolve()
    if args.mode == "install":
        install(config_dir, args.install_directory.expanduser().resolve(), args.node)
    check(config_dir / "mcp_config.json")
