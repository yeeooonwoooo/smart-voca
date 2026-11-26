@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo 스마트 보카를 준비하고 있어요...
python -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo.
  echo 파이썬을 찾지 못했어요. https://www.python.org 에서 설치할 때 "Add python.exe to PATH"를 체크해 주세요.
  pause
  exit /b 1
)
python src\web_app.py
pause
