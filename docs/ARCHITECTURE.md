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
| Trade-offs page | in-app explanation | `app/static/js/pages/architecture.js` (`#/architecture`) |

## Honest limits
- RabbitMQ/Kafka, Google SSO, CloudWatch, Grafana and the AWS load balancer/CDN were written to standard APIs but were **not run
  against live services in development** (no accounts/brokers there). The memory queue, tokens, ACL, rules, encryption, metrics
  and the OAuth flow (with Google mocked) are covered by automated tests.
- Notifications are pulled by the browser (polling). Real push (WebSocket/SSE) is a future step.
- Per-process HTTP metrics carry a `pid` label; business gauges come from the database so all servers agree.
- Delivery is at-least-once: a rare duplicate notification is possible.
