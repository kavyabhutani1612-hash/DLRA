@echo off
cd /d "%~dp0"
if not exist .venv ( python -m venv .venv )
call .venv\Scripts\activate.bat
python -m pip install -q -r requirements.txt
set DEV_OTP=1
if "%ADMIN_TOKEN%"=="" set ADMIN_TOKEN=admin123
if "%JWT_SECRET%"=="" set JWT_SECRET=local-dev-secret-change-me-0123456789
echo App:   http://127.0.0.1:8000
echo Admin: http://127.0.0.1:8000/admin.html  (token: %ADMIN_TOKEN%)
echo Check: python selfcheck.py   (in another window)
python -m uvicorn main:app --host 127.0.0.1 --port 8000
pause
