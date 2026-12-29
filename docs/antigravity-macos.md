# Antigravity на macOS

`host-command.run_command` выполняет команды через `/bin/zsh -lc` в локальной пользовательской сессии. Нужны Node.js 18+ и Python 3.8+.

```sh
python3 setup-antigravity-mcp.py --mode install
```

Установщик копирует сервер в `~/Library/Application Support/AntigravityMCP/host-command-<hash>`, добавляет `host-command` в `~/.gemini/config/mcp_config.json` и правило `always_on` из блока macOS в `ANTIGRAVITY.md`. Остальные MCP сохраняются; изменённые настройки получают резервные копии `.bak`. Повторная установка того же кода использует прежнюю папку. Для Node.js вне PATH укажи `--node /absolute/path/to/node`.

В Antigravity открой **Customizations → Installed → MCP Servers → host-command** и при необходимости нажми **Restart**. Если новый сервер не появился, полностью перезапусти Antigravity: обновления страницы может быть недостаточно. Сервер предоставляет один инструмент `run_command`. Windows-инструмент `open_app` на macOS не публикуется: приложения открываются через `open -a`.

```json
{
  "CommandLine": "printf '%s\\n' $((6 * 7))",
  "Cwd": "/Users/yourname/Projects/my-project",
  "WaitMsBeforeAsync": 5000,
  "IsDaemon": false
}
```

Для фоновых процессов используй `IsDaemon=true` и перенаправляй оба потока в файл задачи (`exec > /path/to/task.log 2>&1; команда`), чтобы вывод не зависел от подключения MCP. Каждый вызов создаёт новую оболочку. Для проектов передавай `Cwd` и проверяй готовность сервисов отдельно.

Установка автоматически проверяет MCP через `initialize`, `tools/list` и `tools/call`: арифметику, UTF-8, рабочую папку, stderr/код ошибки и фоновую работу после отключения клиента. Повторная проверка:

```sh
python3 setup-antigravity-mcp.py --mode check
```

Для изолированной проверки доступны `--config-directory` и `--install-directory`. [Документация MCP Antigravity](https://antigravity.google/docs/ide/mcp).
