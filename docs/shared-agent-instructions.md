# Общие инструкции Codex и Antigravity

- Основные правила хранятся в [корневом AGENTS.md](../AGENTS.md) ветки main.
- На Windows и macOS локальный глобальный `~/.codex/AGENTS.md` содержит только текст из [local-agent-bootstrap.md](local-agent-bootstrap.md). В начале нового чата он направляет агента к актуальному файлу на GitHub.
- В глобальный файл Antigravity `~/.gemini/AGENTS.md` добавлена штатная вставка:

  ```markdown
  @[Shared coding instructions](~/.codex/AGENTS.md)
  ```

  Она вставляет содержимое локального файла Codex. Отдельные правила Antigravity можно оставить в том же файле. Облачные Codex Custom Instructions не нужны для этой схемы. Фоновой синхронизации, скриптов и автопушей нет.
