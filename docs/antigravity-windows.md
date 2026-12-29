# Antigravity в обычной сессии Windows

`host-command.run_command` выполняет команды PowerShell с правами текущего пользователя Windows. Через него доступны CMD, другие интерпретаторы, приложения и фоновые процессы. Глобальная инструкция задаёт этот MCP как инструмент выполнения команд в Antigravity.

Проверено на Antigravity 2.36.0 в Windows. Вызов из Antigravity вернул `42` и рабочий стол `WinSta0\Default`, открыл Калькулятор и тестовое окно, затем закрыл тестовое окно следующей командой. Проверка Windows API подтвердила видимость окна. Фоновая команда продолжила выполнение после закрытия MCP-клиента.

## Установка

Нужны Windows, Node.js 18+ и Python 3.8+. Установщик находит Node.js в `PATH`, а Python через `py -3` или `python.exe`. Запусти из корня репозитория в PowerShell своего обычного сеанса Windows.

```powershell
.\setup-antigravity-mcp.ps1 -Mode Install
```

Установщик копирует код в отдельную папку `%LOCALAPPDATA%\AntigravityMCP\host-command-<hash>`, добавляет запись `host-command` в `%USERPROFILE%\.gemini\config\mcp_config.json` и сохраняет резервные копии изменённых файлов конфигурации. Остальные подключения MCP сохраняются. Повторный запуск с тем же кодом использует ту же папку.

Блок «Antigravity на Windows» из корневого `ANTIGRAVITY.md` становится правилом `always_on` в `%USERPROFILE%\.gemini\config\rules\windows-local-server.md`. При обновлении заменяется ранее установленное правило с тем же именем. Источником текста инструкции служит `ANTIGRAVITY.md`.

В Antigravity открой **Customizations → Installed → MCP Servers → host-command → Restart**. После обновления сервер показывает два включённых инструмента, `run_command` и `open_app`. Установка сама запускает проверку команд через MCP. Для повторной проверки выполни

```powershell
.\setup-antigravity-mcp.ps1 -Mode Check
```

Проверка проходит через `initialize`, `tools/list` и `tools/call`. Она проверяет арифметику, кириллицу, рабочую папку, код ошибки, `WinSta0\Default` и продолжение фоновой работы после отключения клиента.

Если интерпретаторы расположены вне `PATH`, укажи их явно.

```powershell
.\setup-antigravity-mcp.ps1 -Mode Install -NodeExecutable 'C:\Tools\node\node.exe' -PythonExecutable 'C:\Tools\Python\python.exe'
```

Для отдельной тестовой установки доступны параметры `-ConfigDirectory` и `-InstallDirectory`.

## Использование

Попроси Antigravity выполнить команду через `host-command.run_command`. Рабочую папку проекта передавай в `Cwd`. Например, такой вызов запускает Калькулятор и возвращает `42`.

```json
{
  "CommandLine": "Start-Process calc.exe; Write-Output (6 * 7)",
  "Cwd": "C:\\Projects\\my-project",
  "WaitMsBeforeAsync": 5000,
  "IsDaemon": false
}
```

Для длительной работы задавай `IsDaemon=true`. Через 500–10000 мс инструмент возвращает состояние `running`, PID и накопленный вывод. В Windows PID относится к процессу Python, который сопровождает оболочку. Для последующего чтения полного вывода перенаправляй логи в файл проекта. Каждый вызов запускает новую оболочку, поэтому указывай `Cwd` и нужные переменные окружения в каждом вызове.

`open_app` сохраняет быстрый запуск Калькулятора, Блокнота, Paint, Chrome и Edge с проверкой видимого окна. Произвольные программы запускаются через `run_command`.

## Реализация

Исходники находятся в `configs/antigravity/host-command`.

- `server.mjs` обслуживает MCP по stdio, проверяет параметры и возвращает вывод команды.
- `windows-runner.py` создаёт для PowerShell скрытую консоль через `CREATE_NO_WINDOW` и передаёт stdout/stderr. Запуск сохраняет обычный рабочий стол и допускает видимые GUI-окна. Фоновый процесс продолжает работу при отключении MCP.
- `open-app.ps1` запускает выбранное приложение и проверяет его окно, включая окна UWP внутри `ApplicationFrameHost`.
- `check.py` проверяет установленный сервер.

Основа сервера — `SaidAyad73/host-command-mcp`, коммит `41d6209643b4a6ef593c28705e8fab557e8dae43`. В этой версии добавлены `Cwd`, Python-процесс для Windows, UTF-8 в настройке PowerShell и совместимый инструмент `open_app`. [Исходный проект](https://github.com/SaidAyad73/host-command-mcp/tree/41d6209643b4a6ef593c28705e8fab557e8dae43).

Ошибка скрытого рабочего стола встроенного терминала отслеживается в Antigravity. [Отчёт разработчикам](https://github.com/google-antigravity/antigravity-cli/issues/1099).
