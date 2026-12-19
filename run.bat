@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (
  echo First run: setting things up, this takes a few minutes...
  python -m venv .venv || (echo Python is not installed. Get it from https://www.python.org/downloads/ & pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt || (pause & exit /b 1)
)
.venv\Scripts\python -m app
pause
