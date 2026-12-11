# Server + CDN + Load balancer on AWS (step by step)

Target picture:

```
Users -> CloudFront (CDN, HTTPS, caches /static/*) -> Application Load Balancer -> EC2 #1 \
                                                                                 -> EC2 #2  } -> RDS MySQL
                                                                                 (more later) /     + RabbitMQ
```

Every EC2 runs the same code (this repo) and the same `.env` (same `SECRET_KEY`, `ENCRYPTION_KEY`, `DATABASE_URL`).
**Costs:** an ALB, a second EC2, CloudFront data and Amazon MQ are not all free-tier. Create them, test, and delete what
you do not need. Set a billing alert first (Billing -> Budgets -> 5 USD).

## 1. Second app server
1. EC2 -> your running server -> Actions -> Image and templates -> **Create image** (name `homematch-v1`).
2. Launch instance from that AMI, same instance type, same security group, different Availability Zone (subnet).
3. SSH in and run `bash ~/homematch/deploy/update.sh`. Set `AUTO_INIT=0` in its `.env` (the first server creates tables).

## 2. Application Load Balancer
1. EC2 -> Target Groups -> Create: type *Instances*, protocol HTTP, port 80, **health check path `/healthz`**. Register both servers.
2. EC2 -> Load Balancers -> Create *Application Load Balancer*, internet-facing, pick 2 subnets in 2 zones, new security group allowing 80 (and 443) from anywhere.
3. Listener HTTP:80 -> forward to the target group.
4. On the EC2 security group, allow port 80 **only from the ALB security group** (remove public access).
5. `.env` on both servers: `TRUSTED_PROXIES=2`. Restart. Open the ALB DNS name; refresh and watch the `X-Served-By` header alternate (browser DevTools -> Network).
6. Target group -> Attributes: turn **stickiness off** (login is a signed cookie, any server can answer).

## 3. CDN (CloudFront)
1. CloudFront -> Create distribution. Origin = the ALB DNS name, protocol HTTP only.
2. Behaviours:
   - `/static/*` -> cache policy **CachingOptimized** (CSS, JS, fonts cached at the edge).
   - Default (`*`) -> cache policy **CachingDisabled**, origin request policy **AllViewer** (forwards cookies and headers), all HTTP methods allowed.
3. Our static files are served with `Cache-Control: no-cache` (revalidated), so after a deploy CloudFront fetches the new file. For instant refresh run an invalidation of `/static/*`.
4. Domain + HTTPS: request a certificate in **ACM, region us-east-1**, add your domain as an alternate name on the distribution, then point the domain (Route 53 CNAME/alias) at the distribution. Set `COOKIE_SECURE=1`, `PUBLIC_URL=https://yourdomain.com`, `TRUSTED_PROXIES=3`.

## 4. Continuous deployment
Repository -> Settings -> Secrets and variables -> Actions, add: `EC2_HOSTS` (space-separated public IPs), `EC2_USER` (`ubuntu`), `EC2_SSH_KEY` (private key text).
After that, every push to `main` runs the tests and then updates the servers one at a time (`.github/workflows/ci-cd.yml`).
If a test fails nothing is deployed.

## 5. Message queue
- Easiest: keep `MQ_BACKEND=memory` (no extra software).
- RabbitMQ: **Amazon MQ for RabbitMQ** (managed) or run `rabbitmq` on a small EC2. On each server `pip install -r requirements-extra.txt`,
  set `MQ_BACKEND=rabbitmq` and `RABBITMQ_URL`, and run the consumer once somewhere:
  `flask --app wsgi consume` (make it a systemd service like `homematch.service`).
- Kafka: Amazon MSK is costly for a student project; use only if you must demonstrate Kafka.

## 6. Monitoring and logging
**CloudWatch (simplest on AWS)**
1. Give each EC2 an IAM role with the managed policy `CloudWatchAgentServerPolicy`.
2. `sudo apt install -y amazon-cloudwatch-agent` (or download the .deb from AWS), then
   `sudo mkdir -p /var/log/homematch && sudo chown ubuntu /var/log/homematch` and add `LOG_FILE=/var/log/homematch/app.json` to `.env`.
3. `sudo cp deploy/cloudwatch-agent.json /opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json`
   then `sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a fetch-config -m ec2 -s -c file:/opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json`.
4. CloudWatch -> Logs -> `/homematch/app` (one JSON line per request/event; search by `request_id`). Add alarms: ALB `HTTPCode_Target_5XX_Count`, `TargetResponseTime`, `UnHealthyHostCount`, EC2 CPU.

**Grafana (dashboards)**
- Set `METRICS_TOKEN` in `.env`. Run Prometheus + Grafana (`docker compose -f docker-compose.prod.yml up prometheus grafana` on a small server,
  after editing `deploy/prometheus.yml` targets to your servers' private IPs port 8000 and opening that port from the Prometheus server only),
  or use Amazon Managed Grafana. Useful panels: `sum(rate(hm_http_requests_total[1m]))`, `histogram_quantile(0.95, sum by (le) (rate(hm_http_request_seconds_bucket[5m])))`,
  `hm_bookings`, `hm_workers_available`, `rate(hm_mq_fallback_total[5m])`.
- Port 8000 must not be open to the internet: only the load balancer and Prometheus may reach it.

## 7. Encrypt existing phone numbers (one time)
Set `ENCRYPTION_KEY` in `.env` (keep a copy somewhere safe: losing it makes phone numbers unreadable), then on one server:
`cd /srv/homematch && set -a && . ./.env && set +a && .venv/bin/flask --app wsgi encrypt-phones`

## 8. Password recovery: email, SMS, Redis
1. **Email (needed for OTP by email).** Easiest: a Gmail account with 2-step verification on, then Google Account -> Security -> App passwords.
   In `.env`: `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USER=you@gmail.com`, `SMTP_PASSWORD=<app password>`, `MAIL_FROM=HomeMatch <you@gmail.com>`.
   For a real launch use **Amazon SES** (SMTP endpoint `email-smtp.ap-south-1.amazonaws.com`) with a verified domain.
2. **Redis (OTP expiry with TTL).** AWS **ElastiCache for Redis** (or `sudo apt install redis-server` on one EC2, bound to the private IP, reachable only from your app servers).
   `.env`: `REDIS_URL=redis://<endpoint>:6379/0`, then `pip install -r requirements-extra.txt`. Without Redis the SQL table `otp_codes` does the same job.
3. **OTP secret.** `.env`: `OTP_SECRET=<long random string>` (`python -c "import secrets;print(secrets.token_hex(32))"`). Changing it invalidates any code that is in flight.
4. **SMS (optional).** Create a Twilio account and set `TWILIO_SID`, `TWILIO_TOKEN`, `TWILIO_FROM`. SMS to Indian numbers also needs DLT registration; until then users can choose email.
5. **Test.** Open the site -> Log in -> "Forgot password?". For a quick demo without SMTP you can set `OTP_DEV_ECHO=1` and read the code with
   `sudo journalctl -u homematch | grep dev.message`. Switch it back to `0` before real users arrive.
6. **Google and Facebook buttons** appear when `GOOGLE_CLIENT_ID/SECRET` or `FACEBOOK_CLIENT_ID/SECRET` are set. Redirect URI to register:
   `https://yourdomain/api/auth/oauth/google/callback` (and `.../facebook/callback`). Set `PUBLIC_URL=https://yourdomain`.
