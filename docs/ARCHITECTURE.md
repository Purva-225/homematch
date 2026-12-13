# HomeMatch architecture

| Area | What is in the code | File |
|---|---|---|
| Server + CDN + load balancer | stateless Gunicorn servers, nginx/ALB balancing, CloudFront caching, rolling deploy | `deploy/`, `docker-compose.prod.yml`, `.github/workflows/ci-cd.yml` |
| CAP: consistency (payments, bookings) | MySQL transactions, `FOR UPDATE` lock order, unique keys, retries | `app/services.py` |
| CAP: availability (notifications) | publish after commit, in-process fallback queue, at-least-once | `app/mq.py` |
| Asynchronous processing | memory queue (default), RabbitMQ, Kafka | `app/mq.py` |
| Monitoring and logging | JSON logs + request id, Prometheus `/metrics`, CloudWatch/Grafana configs | `app/observability.py`, `deploy/` |
| Tokens | signed scoped bearer tokens, revoked by password change | `app/security.py`, `POST /api/auth/token` |
| SSO / OAuth | Google authorization-code flow | `app/oauth.py` |
| ACL | role -> permission table, `need("booking:create")` | `app/security.py`, `app/api.py` |
| Rule engine | booking policy as data | `app/rules.py` |
| Encryption | Fernet-encrypted phone column, key rotation | `app/security.py` |
| Password recovery (OTP) | HMAC-hashed code, 5 min TTL (Redis, SQL fallback), 3 attempts, resend replaces, cooldown + hourly cap, no enumeration | `app/otp.py`, `app/api.py` |
| Background email/SMS | queue + worker, encrypted jobs, retry with backoff 1/3/10/30/60 s | `app/mq.py`, `app/delivery.py` |
| Password rules | server-enforced + live checklist | `app/passwords.py`, `ui.js` |
| Google + Facebook login | OAuth with provider-id identities | `app/oauth.py` |

## Pricing AI (fair salary)
Six regression algorithms, each with a real job. Lasso selects features first; Ridge gives stable price drivers when features are correlated; Polynomial draws the experience curve; a small Decision Tree explains each price; Random Forest gives the price range from the spread of its trees (scaled so about 90% of unseen workers fall inside); Gradient Boosting (or whichever wins cross-validation) gives the headline price. Training is offline (`flask --app wsgi train-models`) and writes a JSON file; serving a price takes about 10 ms and uses NumPy only. API: `GET /api/estimate`, `GET /api/ml/report`, `GET /api/ml/salary-path`. Page: `#/ml`. Facts the caller does not know (jobs done, ID verified...) are filled with typical values: jobs done from experience, verified = yes, locality tier 1.

## Honest limits
- The salary data is simulated from a known rule, so the error numbers show what each algorithm can learn in that setting, not accuracy on real Indian wages. Retrain on real bookings when you have them.
- Real email needs SMTP settings (Gmail app password or AWS SES). Real SMS needs a gateway account (Twilio); Indian SMS also needs DLT registration. Until then use `OTP_DEV_ECHO=1` for a demo only.
- Redis and the SQL fallback were tested (Redis through a fake server). Real Redis, SMTP, Twilio, Google and Facebook were not exercised against live services.
- RabbitMQ/Kafka, Google SSO, CloudWatch, Grafana and the AWS load balancer/CDN were written to standard APIs but were **not run
  against live services in development** (no accounts/brokers there). The memory queue, tokens, ACL, rules, encryption, metrics
  and the OAuth flow (with Google mocked) are covered by automated tests.
- Notifications are pulled by the browser (polling). Real push (WebSocket/SSE) is a future step.
- Per-process HTTP metrics carry a `pid` label; business gauges come from the database so all servers agree.
- Delivery is at-least-once: a rare duplicate notification is possible.

## Dispatch, pricing and fraud

Candidate workers are retrieved by skill, city and availability, minus anyone the customer previously let go. Each (request, worker) pair becomes one feature row; a stack of tree ensembles scores it 0-100; a Hungarian assignment solves the joint choice when several requests compete for the same workers. Surge multiplier comes from a tree model on demand, supply, hour, area heat and trend, capped by policy. Fraud returns only a score; `fraud.policy` maps it to an action. Nothing here is shown to users beyond friendly text.
