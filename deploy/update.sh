#!/usr/bin/env bash
# Run on each app server:  ~/homematch/deploy/update.sh      (also called by the GitHub Actions deploy job)
# Pulls the latest code, copies it to /srv/homematch (keeps .env), restarts, and waits until /healthz answers.
set -euo pipefail
cd ~/homematch
git fetch origin main && git reset --hard origin/main
sudo rsync -a --exclude .env --exclude .venv --exclude .git --exclude '*.db' ~/homematch/ /srv/homematch/
/srv/homematch/.venv/bin/pip install -q -r /srv/homematch/requirements.txt
sudo systemctl restart homematch
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/healthz >/dev/null; then echo "healthy after ${i}s"; exit 0; fi
  sleep 1
done
echo "server did not become healthy" >&2; sudo journalctl -u homematch -n 30 --no-pager; exit 1
