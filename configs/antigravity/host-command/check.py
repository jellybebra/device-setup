"""Verify the installed Antigravity MCP through its real stdio entry point."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading


class McpClient:
    def __init__(self, config):
        self.errors = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            [config["command"], *config.get("args", [])],
            env=dict(os.environ, **config.get("env", {})),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.errors,
            text=True,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self.responses = queue.Queue()
        self.reader = threading.Thread(target=self.read_responses, daemon=True)
        self.reader.start()
        self.request_id = 0

    def read_responses(self):
        for line in self.process.stdout:
            self.responses.put(line)
        self.responses.put(None)

    def request(self, method, params):
        self.request_id += 1
        self.process.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": self.request_id,
            "method": method, "params": params,
        }) + "\n")
        self.process.stdin.flush()
        line = self.responses.get(timeout=20)
        if line is None:
            self.errors.seek(0)
            raise RuntimeError(self.errors.read().decode("utf-8", errors="replace"))
        response = json.loads(line)
        assert response["id"] == self.request_id, response
        assert "error" not in response, response
        return response["result"]

    def call(self, command, cwd, daemon=False, wait=10000):
        result = self.request("tools/call", {
            "name": "run_command",
            "arguments": {
                "CommandLine": command,
                "Cwd": str(cwd),
                "WaitMsBeforeAsync": wait,
                "IsDaemon": daemon,
            },
        })
        return result, json.loads(result["content"][0]["text"])

    def close(self):
        if not self.process.stdin.closed:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
            raise
        finally:
            self.reader.join(timeout=2)
            self.process.stdout.close()
            self.errors.close()


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def check(config_path):
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    server = config["mcpServers"]["host-command"]
    assert not server.get("disabled", False), "host-command is disabled"
    if "enabledTools" in server:
        assert "run_command" in server["enabledTools"], "run_command is filtered out"
    assert "run_command" not in server.get("disabledTools", [])

    with tempfile.TemporaryDirectory(prefix="antigravity-mcp-check-") as directory:
        cwd = Path(directory)
        client = McpClient(server)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        background_handle = None
        try:
            initialized = client.request("initialize", {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "device-setup-check", "version": "1"},
            })
            client.process.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            client.process.stdin.flush()
            tools = client.request("tools/list", {})
            assert {"run_command", "open_app"} <= {tool["name"] for tool in tools["tools"]}

            result, output = client.call("Write-Output (6 * 7)", cwd)
            assert not result.get("isError"), output
            assert output["exitCode"] == 0 and output["stdout"].strip() == "42", output

            _, output = client.call("Write-Output '\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 UTF-8'", cwd)
            assert output["stdout"].strip() == "\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 UTF-8", output
            _, output = client.call("(Get-Location).Path", cwd)
            assert Path(output["stdout"].strip()).resolve() == cwd.resolve(), output
            result, output = client.call("exit 7", cwd)
            assert result["isError"] and output["exitCode"] == 7, output

            probe = """
import ctypes, json
from ctypes import wintypes
u = ctypes.WinDLL("user32", use_last_error=True)
k = ctypes.WinDLL("kernel32")
u.GetProcessWindowStation.restype = wintypes.HANDLE
u.GetThreadDesktop.argtypes = [wintypes.DWORD]
u.GetThreadDesktop.restype = wintypes.HANDLE
u.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
def name(handle):
    value = ctypes.create_unicode_buffer(512)
    needed = wintypes.DWORD()
    if not u.GetUserObjectInformationW(handle, 2, value, ctypes.sizeof(value), ctypes.byref(needed)):
        raise ctypes.WinError(ctypes.get_last_error())
    return value.value
print(json.dumps({"station":name(u.GetProcessWindowStation()), "desktop":name(u.GetThreadDesktop(k.GetCurrentThreadId()))}))
"""
            probe_path = cwd / "desktop-probe.py"
            probe_path.write_text(probe, encoding="utf-8")
            python = server["env"]["HOST_COMMAND_PYTHON"]
            result, output = client.call("& " + ps_quote(python) + " " + ps_quote(probe_path), cwd)
            assert not result.get("isError"), output
            desktop = json.loads(output["stdout"])
            assert desktop == {"station": "WinSta0", "desktop": "Default"}, desktop

            marker = cwd / "background-result.txt"
            command = (
                "Start-Sleep -Seconds 2; [IO.File]::WriteAllText("
                + ps_quote(marker) + ", 'background-ok')"
            )
            result, output = client.call(command, cwd, daemon=True, wait=500)
            assert not result.get("isError") and output["status"] == "running", output
            background_handle = kernel.OpenProcess(0x00100000, False, output["pid"])
            if not background_handle:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            try:
                client.close()
            finally:
                if background_handle:
                    try:
                        # The worker must release its current directory before cleanup.
                        assert kernel.WaitForSingleObject(background_handle, 10000) == 0
                    finally:
                        kernel.CloseHandle(background_handle)

        assert marker.read_text() == "background-ok", "Background command stopped with MCP"

    print(json.dumps({
        "server": initialized["serverInfo"],
        "arithmetic": 42,
        "desktop": desktop,
        "utf8": "ok",
        "workingDirectory": "ok",
        "exitCode": "ok",
        "backgroundAfterDisconnect": "ok",
    }, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    check(parser.parse_args().config)
