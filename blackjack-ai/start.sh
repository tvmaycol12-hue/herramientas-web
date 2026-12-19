#!/usr/bin/env bash
# Arranca Blackjack AI (API + dashboard). Uso: ./start.sh [puerto]
set -e
cd "$(dirname "$0")/backend"
PORT="${1:-8000}"
python3 -m pip install -q -r requirements.txt
IP=$(python3 -c "import socket;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.connect(('10.255.255.255',1));print(s.getsockname()[0])" 2>/dev/null || echo "localhost")
echo "Dashboard:  http://localhost:${PORT}   ·   desde el iPhone (misma Wi-Fi): http://${IP}:${PORT}"
echo "API docs:   http://localhost:${PORT}/docs"
exec python3 -m blackjack_ai serve --host 0.0.0.0 --port "$PORT"
