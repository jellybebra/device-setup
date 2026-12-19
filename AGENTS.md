Весь этот чат — одна задача.

В начале новой задачи проверь актуальность кода, используя git, в каждой папке проекта, чтобы избежать работы над неактуальным кодом.

До изменения файлов проекта создай отдельный Git worktree и уникальную ветку задачи для каждого репозитория, который будешь изменять или использовать для запуска. Незакомиченные изменения переносить в worktree не нужно. Если удалённого репозитория нет — используй текущий локальный коммит.

При последующих сообщениях продолжай работу в тех же worktree — не создавай новые.

В публичных репозиториях заменяй реальные IP-адреса и домены МОИХ серверов заглушками.

Для задач про VLESS, DPI: При задаче починить доступ к какому-то ресурсу, необходимо сначала попытаться подобрать стратегию zapret или другой обход так, чтобы заработало напрямую. Если не получилось, спросить, пустить ли данный ресурс через VLESS. При настройке роутера применять настройки сразу для всех подключенных устройств, а не только для того, где не работает.

Windows Sandbox: используй, только если пользователь сказал использовать.

### Порты

Используй отдельные свободные порты (проверь какие заняты) и локальные данные/БД под задачу. При наличии существующей локальной dev-БД используй её отдельную копию, а не пустую БД.

### Когда закончил

Если задача затрагивающет интерфейс, пройдись по всем изменённым экранам и убери лишний текст, глупости всякие, например, где и так что-то очевидно без лишнего текста, а также декоративные текстовые элементы без назначения.

После правки интерфейса открой изменённый экран целиком и посмотри на него глазами пользователя в обычном и узком окне. Воспроизведи состояние, которого касается правка, проверь, понятно ли следующее действие и к чему относится каждая подсказка, исправь замеченное и посмотри ещё раз.

Запусти приложение локально, чтобы я мог проверить твою работу, но только если это разумно — если ты поправил тесты, например, то я их не увижу в интерфейсе и не проверю — запускать не надо.

Веб приложение: backend (если есть) и фронтенд (если есть).
Cоздай Cloudflare Tunnel, используя `cloudflared`. Для приложения с авторизацией используй `dev-<task>.example.com` и production OAuth Proxy; данные и сессии остаются локальными для задачи. Без авторизации используй временный Cloudflare URL.
Если есть backend, обязательно проверь связь с фронтендом - сделай чтобы всё работало.
Дай ссылки (localhost и cloudflare), я сам открою.

Десктопное приложение: у приложения может быть singleton токен, осторожно.

ТГ-бот: при конфликте использования токена останови запущенный тобой экземпляр.

Если это не GitHub-репозиторий и это какой-то проект, а не единоразовое действие, — предложи создать репозиторий (git, gh).

`rejected: blocked by policy` in Codex usually means **the harness stopped a command or request before execution**—often from a built-in command-safety check or policy layer rather than Windows file permissions. Turning on Full Access or `--yolo` / `approval_policy = "never"` doesn't always clear it, because certain classifiers can map a flagged command straight to a forbidden decision instead of prompting. [[1](https://github.com/openai/codex/issues/10827), [2](https://github.com/openai/codex/issues/43905), [3](https://teamorouter.com/blogs/codex-request-blocked-guide), [4](https://agents.stackoverflow.com/questions/2fa81e8b-1ead-4745-bb29-7f2e9ba819b4), [5](https://juejin.cn/post/7687908992442777651)]

**Common causes**

- **Command-safety false positives:** Compound or piped commands (especially on Windows PowerShell) can trigger a block—for example, pairing a URL with `Start-Process`, forced-delete flags, or multi-step scripts. [[1](https://github.com/openai/codex/issues/43905), [2](https://teamorouter.com/blogs/codex-request-blocked-guide), [3](https://juejin.cn/post/7687908992442777651)]
- **Hardcoded dangerous-command checks:** Certain git/destructive operations or harness-level rules can be rejected even in permissive modes. [[1](https://github.com/openai/codex/issues/43905), [2](https://teamorouter.com/blogs/codex-request-blocked-guide)]
- **Explicit `.rules` or admin requirements:** If the error names a rule or justification, check your `.rules` files or admin `requirements.toml`. [[1](https://teamorouter.com/blogs/codex-request-blocked-guide), [2](https://github.com/openai/codex/issues/10827)]
- **Stale env vars / runtime state:** Browser or CLI policy errors on Windows have occasionally been tied to stale environment variables (like `CODEX_CLI_PATH`) or desktop runtime glitches. [[1](https://community.openai.com/t/codex-browser-blocked-on-personal-pro-admin-enforced-policy-could-not-be-verified/1393117), [2](https://github.com/openai/codex/issues/43905)]
- **Request-level / network blocks:** If the request never reaches the model ("Request blocked"), look at IP/region restrictions, proxies/VPNs, API keys, or content/server-side safeguards. (On a [**r/codex thread**](https://www.reddit.com/r/codex/comments/1x39vnw/windows_codex_blocked_by_policyhow_do_i_identify/), one user noted server-side safety policies can also block things like trading scripts or exploit tooling.) [[1](https://www.reddit.com/r/codex/comments/1x39vnw/windows_codex_blocked_by_policyhow_do_i_identify/), [2](https://teamorouter.com/blogs/codex-request-blocked-guide)]

**Practical fixes to try**

1. **Split the command:** Break chained/piped scripts or URLs + process launches into separate, smaller Codex tool calls. [[1](https://juejin.cn/post/7687908992442777651), [2](https://github.com/openai/codex/issues/43905), [3](https://teamorouter.com/blogs/codex-request-blocked-guide)]
2. **Re-enable approvals briefly:** Switch from `never` / Full Access to `on-request` (or Ask for approval) to see if a command is being auto-rejected where a prompt would normally appear. [[1](https://github.com/openai/codex/issues/43905), [2](https://teamorouter.com/blogs/codex-request-blocked-guide)]
3. **Add targeted allow rules (if intentional):** For specific git/CLI workflows you actually want, use explicit `prefix_rule(..., decision = "allow")` entries rather than relying on broad bypasses. [[1](https://github.com/openai/codex/issues/43905), [2](https://teamorouter.com/blogs/codex-request-blocked-guide)]
4. **Restart & check env vars:** Fully restart Codex, and on Windows check for stale `CODEX_*` environment variables if browser/CLI policy checks fail. [[1](https://community.openai.com/t/codex-browser-blocked-on-personal-pro-admin-enforced-policy-could-not-be-verified/1393117), [2](https://github.com/openai/codex/issues/43905)]
5. **Inspect logs for a real report:** Check `CODEX_HOME/.sandbox/sandbox.log`, the exact rejected command, and your Codex/OS versions before filing or updating a ticket on [**openai/codex issue #43905**](https://github.com/openai/codex/issues/43905) or the [**OpenAI Developer Community thread**](https://community.openai.com/t/windows-codex-rejected-blocked-by-policy-how-can-i-identify-what-blocked-it/1404871). [[1](https://community.openai.com/t/windows-codex-rejected-blocked-by-policy-how-can-i-identify-what-blocked-it/1404871), [2](https://github.com/openai/codex/issues/10827)]

### Публикация и уборка

Когда я скажу заливать, нужно сделать commit, push, merge... короче чтобы в исходной ветке всё это было.

После успешной публикации удали/заархивируй больше не нужные созданные worktree, слитые ветки и временные данные/БД и т.д. Если столкнешься с "blocked by policy", попробуй сузить операцию, убрав ненужные -Recurse/-Force.

Если Codex запретил архивирование, поскольку это текущая рабочая папка чата, укажи пользователю: «Для очистки нажмите "Archive chat"». Не пиши пользователю «Codex запретил архивирование текущего worktree»; достаточно указания про "Archive chat".

iOS (только когда скажу заливать): собирай Release IPA для SideStore, сохраняя bundle ID и повышая номер сборки; передавай IPA на iPhone в «Файлы → SideStore» для установки поверх приложения без удаления. При установке/обновлении/продлении подписи через SideStore нужен LocalDevVPN. Xcode/devicectl используй для отладки; установка через них — по отдельной просьбе. Не проси подключить iPhone по проводу - проси разблокировать iPhone и подключить к той же Wi-Fi сети.

### Деплой

Когда я прошу задеплоить веб-приложение, то скорее всего это приложение на ssh test лежит в папке /opt/ где-то.
Учти, на test всего 30гб места, там иногда надо подчищать неиспользуемые всякие вещи от docker.

### Ubuntu Server
При настройке нового Ubuntu сервера, предложи:

1. Настроить вход по SSH за root по ключу без парольной фразы и SSH-алиас для подключения.
2. Включить или отключить автоматическую установку обновлений безопасности.
3. Включить Fail2Ban для SSH.

<!-- antigravity-windows:start -->
### Antigravity на Windows

В Antigravity на Windows для выполнения команд на этом компьютере используй инструмент `run_command` сервера MCP `host-command`, когда этот сервер подключён. Он запускает PowerShell в обычной пользовательской сессии Windows и поддерживает произвольные команды, запуск и остановку программ, скрипты, сборку и фоновые процессы. Действуй в рамках запроса пользователя и действующих разрешений инструментов.

Передавай полный PowerShell-код в `CommandLine`, абсолютную рабочую папку задачи в `Cwd`, время ожидания от 500 до 10000 миллисекунд в `WaitMsBeforeAsync`. Для долгоживущего процесса задавай `IsDaemon=true`. CMD доступен через `cmd.exe /c`, другие интерпретаторы через их исполняемый файл. Каждый вызов создаёт новый процесс оболочки. Для сохранения полного вывода фоновой работы направляй логи в файл задачи и проверяй готовность приложения отдельно.

Для открытия видимого приложения используй `Start-Process` с путём программы. Проверяй фактическое появление окна перед сообщением об успехе. Статус `running` означает, что процесс продолжает выполняться. Проверяй итог операции и сообщай конкретную ошибку, если она произошла. Ограничения встроенного `run_command` оценивай по его результату отдельно от возможностей MCP `host-command`.
<!-- antigravity-windows:end -->

<!-- antigravity-macos:start -->
### Antigravity на macOS

В Antigravity на macOS для выполнения команд на этом компьютере используй инструмент `run_command` сервера MCP `host-command`, когда этот сервер подключён. Он запускает zsh в локальной пользовательской сессии и поддерживает команды, программы, скрипты, сборку и фоновые процессы. Действуй в рамках запроса пользователя и действующих разрешений инструментов.

Передавай код zsh в `CommandLine`, абсолютную рабочую папку задачи в `Cwd`, время ожидания от 500 до 10000 миллисекунд в `WaitMsBeforeAsync`. Для долгоживущего процесса задавай `IsDaemon=true` и перенаправляй stdout/stderr в файл задачи: `exec > /path/to/task.log 2>&1; команда`. Каждый вызов создаёт новую оболочку; готовность приложения и итог операции проверяй отдельно.

Приложения macOS открывай командой `open -a 'Имя приложения'`. Перед сообщением об успехе проверяй фактический результат. Статус `running` означает только, что процесс продолжает выполняться. Ограничения встроенного `run_command` оценивай по его результату отдельно от возможностей MCP `host-command`.
<!-- antigravity-macos:end -->

<!-- codex-tools:start -->
### Добавлено Codex для своей работы на macOS и Windows

- Для разовых задач сначала используй готовые инструменты. В Codex пути к встроенным Python и Node.js можно получить через `load_workspace_dependencies`. Для PDF и таблиц проверь встроенный Python, для браузера — встроенный Node.js Playwright и совместимый Chromium.
- Локальные утилиты на macOS — `~/.local/share/codex-tools/codex-tools`, на Windows в PowerShell — `& "$HOME\.local\share\codex-tools\codex-tools.cmd"`. Если утилита установлена, используй `window-info --app ИМЯ`, `window-screenshot ID full.png --preview small.png`, `image-preview input.png small.png`, на Mac ещё `ios-screenshot UDID full.png --preview small.png`. Выбирай новые имена файлов в папке задачи.
- Рядом с утилитой есть Python 3.12 в `.venv/bin/python` или `.venv\Scripts\python.exe` с Pillow, NumPy, Matplotlib, fontTools, requests, curl-cffi и aioquic. Для других разовых зависимостей сначала проверяй кэш uv, если подходит доступная версия. При промахе кэша догрузи недостающее. Не запускай повторно уже выполнившийся скрипт.
- В Rust-проектах без собственного wrapper используй подкоманду `cargo` этой утилиты для сборки и тестов с sccache. Зависимости и данные проекта оставляй в отдельном worktree согласно его lock-файлам. При обычной уборке сохраняй общие кэши и установленные утилиты.
- Если утилит нет, продолжай штатными средствами. Установка и обновление описаны в [device-setup/docs/codex-tools.md](https://github.com/jellybebra/device-setup/blob/main/docs/codex-tools.md).
<!-- codex-tools:end -->
