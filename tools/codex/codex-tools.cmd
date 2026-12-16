@echo off
"%~dp0.venv\Scripts\python.exe" -I "%~dp0tool.py" %*
exit /b %errorlevel%
