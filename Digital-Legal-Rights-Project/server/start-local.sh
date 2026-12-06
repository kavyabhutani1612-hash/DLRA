#!/usr/bin/env bash
# Starts the app + backend on your computer (test mode: OTP is shown on screen).
cd "$(dirname "$0")"
if [ ! -d .venv ]; then python3 -m venv .venv || USE_GLOBAL=1; fi
[ -z "$USE_GLOBAL" ] && . .venv/bin/activate
python3 -m pip install -q -r requirements.txt || python3 -m pip install -q --break-system-packages -r requirements.txt
export DEV_OTP=1 ADMIN_TOKEN="${ADMIN_TOKEN:-admin123}" JWT_SECRET="${JWT_SECRET:-local-dev-secret-change-me-0123456789}"
echo "App:   http://127.0.0.1:8000"
echo "Admin: http://127.0.0.1:8000/admin.html   (token: $ADMIN_TOKEN)"
echo "Check: python3 selfcheck.py   (in another terminal)"
python3 -m uvicorn main:app --host 127.0.0.1 --port 8000
