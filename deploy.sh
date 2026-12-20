#!/usr/bin/env bash
# Send the project from this laptop to the home server, test it there, restart the service.
# Usage: ./deploy.sh
# The server (user@host) is read from $SERVER or from the git-ignored file .deploy_target:
#   echo "me@192.168.1.10" > .deploy_target
# Never copies .env, the virtualenv, logs or the server's reservations.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)/"
SERVER="${SERVER:-$(cat "$SRC/.deploy_target" 2>/dev/null || true)}"
if [ -z "$SERVER" ]; then echo 'Set the server first: echo "user@host" > .deploy_target'; exit 1; fi

rsync -av \
  --exclude .venv --exclude __pycache__ --exclude .pytest_cache \
  --exclude .env --exclude transcripts.jsonl --exclude data/reservations.db \
  --exclude .deploy_target --exclude .git \
  "$SRC" "$SERVER:~/parts_voice_agent/"

echo
echo "== Tests on the server =="
ssh "$SERVER" 'cd ~/parts_voice_agent && source .venv/bin/activate \
  && pip install -q -r requirements.txt && python -m pytest -q tests'

echo
echo "== Restart =="
ssh "$SERVER" 'if systemctl --user is-enabled parts-voice-agent >/dev/null 2>&1; then
    systemctl --user restart parts-voice-agent && sleep 3
    if curl -fsS http://127.0.0.1:8765/options >/dev/null; then echo "Service restarted and answering."
    else echo "Service restarted but NOT answering: journalctl --user -u parts-voice-agent -n 50"; exit 1; fi
  else
    echo "Service not installed yet: see deploy/parts-voice-agent.service (restart uvicorn by hand)."
  fi'
