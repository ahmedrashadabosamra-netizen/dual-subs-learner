@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\.installed (
  echo First run: setting things up, this takes a few minutes...
  if exist .venv rmdir /s /q .venv
  python -m venv .venv || (echo Python is not installed. Get it from https://www.python.org/downloads/ & pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt || (pause & exit /b 1)
  type nul > .venv\.installed
)
.venv\Scripts\python -m app
pause
