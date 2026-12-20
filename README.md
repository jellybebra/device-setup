# Device Setup

Конфигурации домашних устройств. Cloudflare Tunnel на Cudy выходит напрямую, а на Huawei AX3 идёт через VLESS.

| Устройство или задача | Что здесь хранится |
| --- | --- |
| [Cudy TR3000](docs/cudy-tr3000.md) | Раздельные маршруты PassWall2 и zapret2, основной и резервный DoH, ограничения прошивки |
| [Huawei AX3](docs/huawei-ax3.md) | Профиль VLESS для debug-прошивки, прямой игровой UDP, совместимая сборка Xray |
| [Happ на iPhone](docs/happ-ios.md) | Локальный профиль маршрутизации, серверная подписка и условия входа по passkey |
| [V2DPI](https://github.com/jellybebra/V2DPI) | Самостоятельный TUN для macOS с правилами Cudy, DPI и VLESS |

**Windows:** [набор приложений после переустановки](docs/windows-reinstall.md),
[команды Antigravity в обычной сессии Windows](docs/antigravity-windows.md),
[голосовой ввод Chrome](docs/chrome-voice-windows.md), [Vencord](docs/vencord.md),
[Minecraft и UPnP](docs/upnp-windows.md), [системные файлы и приложения Xbox](docs/windows.md).

**macOS:** [действие Finder для скачанных приложений](docs/macos.md),
[команды Antigravity на macOS](docs/antigravity-macos.md).

## Codex

[AGENTS.md](AGENTS.md#добавлено-codex-для-своей-работы-на-macos-и-windows) содержит команды для снимков, видео и сборок. [Общие инструкции](docs/shared-agent-instructions.md) подключаются одинаково на обоих компьютерах.

Для одноразовых скриптов используй общий Python 3.12. Нужен [uv](https://docs.astral.sh/uv/getting-started/installation/). Выполни из корня репозитория в zsh или PowerShell. Первую команду пропусти, если окружение уже есть.

```sh
uv venv --python 3.12 "$HOME/.local/share/codex-tools/.venv"
uv pip install --python "$HOME/.local/share/codex-tools/.venv" -r tools/codex/requirements.txt
uv pip check --python "$HOME/.local/share/codex-tools/.venv"
```

[Список пакетов](tools/codex/requirements.txt) можно обновлять повторным запуском двух последних команд. При переходе со старой установки сохрани папку `.venv`. В той же папке, где лежит `.venv`, можно удалить старые файлы `codex-tools`, `codex-tools.cmd`, `mac-windows`, `tool.py` и `.device-setup`.

Для видео нужны FFmpeg и ffprobe, для кэша сборок Rust — sccache, для симулятора iOS — Xcode. На Mac недостающие инструменты можно установить через `brew install ffmpeg sccache`. На Windows установи недостающие пакеты через `winget install -e --id Gyan.FFmpeg.Essentials --scope user` и `winget install -e --id Mozilla.sccache --scope user`, затем открой новое окно PowerShell.
