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

**Codex:** [окружение Python, снимки окон и кэш Rust на macOS и Windows](docs/codex-tools.md).
