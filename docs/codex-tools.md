# Утилиты Codex для macOS и Windows

[Исходники и зафиксированные версии пакетов](../tools/codex/) хранятся в Git.
Установщик копирует программу в `~/.local/share/codex-tools` и создаёт там отдельное
окружение Python 3.12. Его можно использовать из любого worktree. После удаления
ветки утилиты остаются доступны. PATH и настройки Cargo не меняются.

## Установка и обновление

Запускай из корня актуального worktree `device-setup`. Для обновления повтори те же команды.
Установщик сначала пробует локальный кэш uv. Если пакетов не хватает, он получает
их по [uv.lock](../tools/codex/uv.lock). При `UV_OFFLINE=1` сеть не используется.
Для первой установки нужен [uv](https://docs.astral.sh/uv/getting-started/installation/).

### macOS

Для поиска окон нужен Swift из Xcode или Command Line Tools. Для снимков симулятора нужен Xcode.
Если утилит нет, установи их через `brew install uv sccache`. Затем выполни

```sh
uv run --no-project --python 3.12 python tools/codex/install.py
tools="$HOME/.local/share/codex-tools/codex-tools"
"$tools" doctor
"$tools" window-info --app Finder
```

### Windows x64

Если uv отсутствует, выполни `winget install --id=astral-sh.uv -e`, затем открой новое окно PowerShell.
Для Rust можно дополнительно установить [sccache](https://github.com/mozilla/sccache/releases)
и добавить его в PATH. В обычной пользовательской сессии выполни

```powershell
uv run --no-project --python 3.12 python tools/codex/install.py
$tools = "$HOME\.local\share\codex-tools\codex-tools.cmd"
& $tools doctor
& $tools window-info --app explorer
```

## Команды

Передавай аргументы после `"$tools"` в zsh или `& $tools` в PowerShell.
Указывай новые имена PNG в существующей папке задачи. Совпадающие имена и замена файлов запрещены.

| Аргументы | Результат |
| --- | --- |
| `doctor` | Пути к Python и sccache, версии библиотек |
| `window-info --pid 1234` | JSON с ID видимых окон, приложением, PID и границами без заголовков документов |
| `window-info --app Editor` | Поиск по части имени приложения без учёта регистра |
| `window-screenshot 123 full.png --preview small.png --size 900` | Снимок окна с ID из window-info и уменьшенная копия |
| `ios-screenshot booted full.png --preview small.png` | Снимок запущенного симулятора iOS на Mac. Для нескольких симуляторов укажи UDID вместо booted |
| `image-preview photo.jpg small.png --size 800` | Превью с сохранением пропорций без увеличения исходника |
| `cargo test --locked` | Тесты в текущем проекте с локальным кэшем компиляции при доступном sccache |

Координаты окон на Mac указаны в точках, поэтому пиксельные размеры снимка на Retina могут отличаться.
На Windows нужен интерактивный рабочий стол. Снимки отдельных аппаратно ускоренных окон могут оказаться пустыми.
Проверяй изображение. Команда не делает снимок всего рабочего стола при ошибке выбора окна.

Для разовых скриптов используй Python из пути `doctor`. Доступны Pillow, NumPy, Matplotlib, fontTools, aioquic, certifi, curl-cffi
и requests, на Windows также psutil. Для файлов проекта используй его окружение и lock-файлы.
При нехватке разовой зависимости можно проверить кэш командой
`uv run --no-project --offline --python 3.12 --with pymupdf python -c "import pymupdf"`.
Если нужной версии нет, разреши uv получить её при наличии сети. Выполни сам скрипт один раз.

## Rust

Подкоманда `cargo` передаёт `RUSTC_WRAPPER` только дочернему процессу. Если sccache отсутствует,
запускается обычный Cargo. Переменные `RUSTC_WRAPPER` и `CARGO_BUILD_RUSTC_WRAPPER` имеют приоритет.
Если в `.cargo/config.toml` уже задан другой wrapper, запускай Cargo напрямую.
Не объединяй папки target разных задач. Для проверки запусти одинаковую сборку в двух свежих
worktree одного коммита и сравни `sccache --show-stats` до и после. [Часть вызовов rustc не кэшируется](https://github.com/mozilla/sccache/blob/main/docs/Rust.md).

## Проверка и удаление

В каталоге `tools/codex` запусти `python -m unittest -v` через Python из `doctor`.
Изменения зависимостей вноси в pyproject.toml и обновляй uv.lock командой `uv lock`.
Для удаления локальной установки достаточно удалить папку `~/.local/share/codex-tools`
с меткой `.device-setup`. Установленные отдельно uv и sccache, репозиторий и общие кэши сохранятся.
