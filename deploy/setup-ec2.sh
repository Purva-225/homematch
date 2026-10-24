#!/usr/bin/env bash
# Run on a fresh Ubuntu 22.04/24.04 EC2 instance:  bash deploy/setup-ec2.sh
set -euo pipefail
sudo apt-get update
sudo apt-get install -y python3-venv python3-pip nginx git
sudo mkdir -p /srv/homematch && sudo chown "$USER" /srv/homematch
rsync -a --exclude .venv --exclude .git ./ /srv/homematch/
cd /srv/homematch
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
[ -f .env ] || { echo "Create /srv/homematch/.env from .env.example first"; exit 1; }
set -a; . ./.env; set +a
.venv/bin/flask --app wsgi init-db          # creates tables + admin
sudo cp deploy/homematch.service /etc/systemd/system/
sudo cp deploy/nginx.conf /etc/nginx/sites-available/homematch
sudo ln -sf /etc/nginx/sites-available/homematch /etc/nginx/sites-enabled/homematch
sudo rm -f /etc/nginx/sites-enabled/default
sudo systemctl daemon-reload
sudo systemctl enable --now homematch
sudo nginx -t && sudo systemctl restart nginx
echo "Done. Open http://<EC2-public-IP>/  and check /healthz"
