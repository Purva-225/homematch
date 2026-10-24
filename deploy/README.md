# Deploy on AWS (RDS MySQL + EC2)

Total time ≈ 30–40 min. Free-tier eligible: `db.t3.micro` RDS + `t3.micro` EC2 (check your account's free-tier offer).

## 1. Database — RDS MySQL
1. AWS Console → **RDS → Create database** → *Standard create* → **MySQL 8.x** → template **Free tier**.
2. DB instance id `homematch-db`, master user `admin`, set a strong password (save it).
3. Public access: **No**. VPC security group: create new `homematch-db-sg`.
4. *Additional configuration* → Initial database name: `homematch`. Create.
5. Wait until Available → copy the **Endpoint** (like `homematch-db.xxxx.ap-south-1.rds.amazonaws.com`).
6. Recommended parameter group values: `transaction_isolation = READ-COMMITTED`, `character_set_server = utf8mb4` (the app already sets READ COMMITTED per connection, so this is optional).

## 2. Server — EC2
1. **EC2 → Launch instance** → Ubuntu 24.04 → `t3.micro` → create a key pair (`.pem`).
2. Security group `homematch-web-sg`: allow **22 (SSH) from My IP**, **80** and **443** from anywhere.
3. Go back to `homematch-db-sg` → inbound rule: **MySQL/Aurora 3306, source = homematch-web-sg**. (Only your server can reach the database.)

## 3. Put the code on the server
```bash
ssh -i key.pem ubuntu@<EC2-public-IP>
git clone https://github.com/<you>/<repo>.git && cd <repo>
cp .env.example .env && nano .env      # fill SECRET_KEY, DATABASE_URL, ADMIN_PASSWORD, COOKIE_SECURE=0 until you have HTTPS
bash deploy/setup-ec2.sh
```
Open `http://<EC2-public-IP>/` and `http://<EC2-public-IP>/healthz` (should say `{"status":"ok"}`).

`DATABASE_URL` format: `mysql://admin:PASSWORD@homematch-db.xxxx.ap-south-1.rds.amazonaws.com:3306/homematch` (if the password has `@ : /` characters, URL-encode them).

## 4. HTTPS (needs a domain)
Point an A record at the EC2 IP, then:
```bash
sudo apt-get install -y certbot python3-certbot-nginx
sudo certbot --nginx -d yourdomain.com
```
Then set `COOKIE_SECURE=1` in `.env` and `sudo systemctl restart homematch`.

## 5. Update later
```bash
cd ~/<repo> && git pull && bash deploy/setup-ec2.sh && sudo systemctl restart homematch
```
Logs: `sudo journalctl -u homematch -f`.

## Alternative: Elastic Beanstalk
`pip install awsebcli` → `eb init -p python-3.12 homematch` → `eb create homematch-env`. In *Configuration → Software → Environment properties* add the same variables as `.env`; in *Database* attach RDS MySQL (or give the RDS endpoint in `DATABASE_URL`). The included `Procfile` starts gunicorn. After first deploy run once: `eb ssh` → `cd /var/app/current && flask --app wsgi init-db`.

## Production checklist
- `SEED_DEMO=0` (no demo accounts), strong `ADMIN_PASSWORD`, long random `SECRET_KEY` (app refuses to start in production without it).
- RDS not public; automated backups on.
- Login throttling is per gunicorn worker (in-memory). For many servers, put it behind AWS WAF / use Redis.
- Payments are **simulated escrow** (no real money). To go live, integrate Razorpay/Stripe in `services._do_pay` and the confirm/refund functions.
- ID verification here is a status workflow; real document upload/KYC would need S3 + a KYC provider.

## Troubleshooting
| Symptom | Fix |
|---|---|
| 502 Bad Gateway | `sudo systemctl status homematch` / `journalctl -u homematch -n 50` |
| `Can't connect to MySQL server` | RDS security group must allow 3306 from the EC2 security group; check endpoint & password |
| `cryptography package is required` | `pip install -r requirements.txt` (included) |
| Login works but logs out | `COOKIE_SECURE=1` on plain HTTP — set to 0 until HTTPS |
| `Access denied` AWS errors | New AWS accounts can have service restrictions; open a Support case (category: Account and billing) |
