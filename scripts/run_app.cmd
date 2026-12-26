@echo off
rem Start the FastAPI web app in offline model mode
set HF_HUB_OFFLINE=1
set HF_ENDPOINT=https://hf-mirror.com
python "%~dp0..\app.py"
