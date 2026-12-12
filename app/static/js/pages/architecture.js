import { h, brandGlyph } from "../ui.js";

// status: "live" = built and tested in this repo, "config" = built, switch on with environment settings,
//         "infra" = needs AWS resources you create (guide in deploy/aws/README.md)
const STATUS = { live: ["ok", "Built and tested"], config: ["info", "Built · enable with settings"], infra: ["warn", "Needs AWS setup"] };

const SECTIONS = [
  { id: "flow", title: "Request path: server + CDN + load balancer", status: "infra",
    lead: "Static files come from a CDN near the user. API calls go through a load balancer to several identical app servers, which share one database.",
    flow: ["Browser", "CDN (CloudFront)", "Load balancer (ALB or nginx)", "App servers (Gunicorn ×N)", "MySQL (RDS)"],
    points: [
      ["CDN", "Fonts, CSS and JavaScript are cached at edge locations, so the first screen loads fast and our servers do less work."],
      ["Load balancer", "Spreads requests across servers and removes a server from rotation when /healthz fails. Any server can answer any request because login uses a signed cookie and all data lives in MySQL."],
      ["App servers", "Stateless: add a server to add capacity. The response header X-Served-By shows which server answered."],
      ["Continuous deployment", "A push to the main branch runs the tests and then updates the servers one by one (GitHub Actions workflow in the repo)."]] },
  { id: "cap", title: "CAP theorem: consistency or availability, chosen per feature", status: "live",
    lead: "When the network or a server fails, a system must choose between giving the latest correct answer (Consistency) and always giving some answer (Availability). We choose per feature, based on what a wrong answer costs.",
    table: [["Feature", "We choose", "Why"],
      ["Payments and money held for a booking", "Consistency (CP)", "A wrong balance or a double charge is unacceptable. We would rather show an error than a wrong number."],
      ["Booking requests and accepting a worker", "Consistency (CP)", "One worker cannot accept two families for the same shift. Locks and unique keys enforce it."],
      ["Notifications", "Availability (AP)", "A notification arriving a second late, or twice, is fine. Booking must never fail because of it."],
      ["Browsing and search", "Availability (AP)", "A rating that is a few seconds old does no harm. Reads can come from a cache or a replica."]] },
  { id: "pay", title: "Payments: consistency with SQL", status: "live",
    lead: "Money logic runs inside MySQL transactions (InnoDB, ACID).",
    points: [
      ["Atomic", "Pay, hold, release and refund each happen in one transaction: all of it or none of it."],
      ["Row locks", "SELECT … FOR UPDATE locks the worker row first and the booking row second, always in that order, so two requests cannot interleave and there are no lock cycles."],
      ["Unique keys", "UNIQUE open_key and slot_key in the database are the last line of defence even if application code had a bug."],
      ["Escrow state machine", "requested → accepted → active (paid, held) → completed (released) or refunded. Every step re-checks the status after taking the lock."],
      ["Retries", "Deadlocks (MySQL 1213) and lock timeouts (1205) are retried automatically."]] },
  { id: "notify", title: "Notifications: availability", status: "live",
    lead: "A notification is stored after the booking has committed, so a slow or broken notification system can never undo or block a booking.",
    points: [
      ["Commit first", "Notifications wait in memory and are published only after the database commit. A rolled-back booking sends nothing."],
      ["Fallback", "If the message broker is down, the notification goes to an in-process queue instead. Users see no error."],
      ["At least once", "Delivery can repeat but is not lost. A rare duplicate is the price of never dropping one."]] },
  { id: "mq", title: "Asynchronous processing with a message queue", status: "config",
    lead: "Slow or optional work happens outside the request. The request returns immediately.",
    table: [["Backend", "Setting", "Good for"],
      ["In-process queue", "MQ_BACKEND=memory (default)", "One server, no extra software. Messages are lost if the process crashes."],
      ["RabbitMQ", "MQ_BACKEND=rabbitmq + RABBITMQ_URL", "Durable queue, acknowledgements, simple task delivery. Our recommended next step."],
      ["Kafka", "MQ_BACKEND=kafka + KAFKA_BROKERS", "Very high volume, ordered per user, replay of old events. More to operate."]],
    note: "For RabbitMQ or Kafka, run the consumer as a separate process: flask --app wsgi consume." },
  { id: "obs", title: "Monitoring and logging", status: "config",
    lead: "Logs say what happened. Metrics say how healthy the system is right now.",
    points: [
      ["Structured logs", "One JSON line per request and per business event (booking.created, auth.login_failed, access.denied). Every line carries a request id, so one user action can be followed across logs."],
      ["Metrics", "GET /metrics (Prometheus format, protected by a token): request counts, latency histograms, queue counters, bookings by status, workers available."],
      ["Grafana", "Prometheus scrapes /metrics and Grafana draws dashboards. docker-compose.prod.yml starts all three."],
      ["AWS CloudWatch", "The CloudWatch agent ships the JSON logs and the metrics; alarms notify you when errors or latency rise."]] },
  { id: "sec", title: "Security", status: "live",
    points: [
      ["Tokens for authorization", "API clients call POST /api/auth/token and receive a signed, one-hour token that carries only the permissions they asked for. Changing the password invalidates old tokens."],
      ["SSO and OAuth", "“Continue with Google” uses the OAuth 2.0 authorization-code flow with a state check and a verified email. Switch it on by setting GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET."],
      ["Access control list", "One table maps each role to permissions such as booking:create or admin:manage. Routes ask for a permission, never for a role name. Denials are logged."],
      ["Rule engine", "Business policy is a list of rules (worker available, shift matches, queue limit, fair-pay floor, request rate limit). Change a rule without touching booking code."],
      ["Encryption", "Phone numbers are encrypted in the database (Fernet, with key rotation). Passwords are salted hashes. Traffic uses HTTPS. Cookies are HttpOnly."]] },
  { id: "recovery", title: "Password recovery with one-time codes (OTP)", status: "config",
    lead: "Forgot your password? Ask for a 6-digit code, enter it with a new strong password, and you are back in.",
    points: [
      ["Stored as a hash", "The code is never saved. We keep an HMAC (a hash made with a secret server key), so a leaked database or Redis copy cannot reveal codes."],
      ["Expires in 5 minutes", "In Redis the key has a TTL and disappears by itself. Without Redis the database row carries an expiry time."],
      ["3 attempts", "After 3 wrong guesses the code is destroyed. A hacker would need a new code each time, and new codes are limited to one every 30 seconds and five per hour."],
      ["Resend", "Pressing Resend makes a new code and kills the old one. Only the latest code ever works, and each code works once."],
      ["Background sending", "Email and SMS are slow, so the request only puts a job in the queue. A worker calls the email server or SMS gateway and retries after 1, 3, 10, 30 and 60 seconds if it fails. The job is encrypted while it waits."],
      ["No account guessing", "The answer is the same for an email that has no account, so nobody can use the form to find out who is registered."],
      ["Strong passwords", "At least 8 characters with an uppercase letter, lowercase letter, number and special character, and not your email name or a common password. A live checklist shows progress."],
      ["After a change", "Every other device and token is signed out, and an email tells you the password changed."],
      ["Other ways in", "Continue with Google or Facebook (identified by the provider account id; an unverified Facebook email is never linked to an existing account)."]] },
  { id: "trade", title: "Trade-offs we made", status: "live",
    table: [["Choice", "What we picked", "What we gave up"],
      ["Push vs pull", "Pull: the app asks for new notifications every few seconds. Simple and works on any server.", "Not instant. Push (WebSockets or server-sent events) is instant but keeps a connection open per user and needs a different server setup."],
      ["Consistency vs availability", "Consistency for money and bookings, availability for notifications and browsing.", "During a database failure, payments stop instead of guessing."],
      ["SQL vs in-memory", "SQL (MySQL) is the source of truth for everything.", "A database read is slower than memory. A cache such as Redis can be added for hot reads like search results, with a short expiry."],
      ["Thought process", "Start simple (one database, stateless servers), measure with metrics, then add queues and caches where the numbers show pain.", "We do not pre-build for traffic we do not have yet."],
      ["Accuracy", "Six salary models compete under cross-validation and the best one sets the price. We always show a range, and a small decision tree explains why (see the pricing AI page, #/ml).", "The most accurate model (gradient boosting) is harder to explain than a straight line, so the explanation comes from a separate readable tree and from Ridge price drivers."]] },
];

const table = (rows) => h("div", { class: "tbl-wrap" }, h("table", { class: "arch-table" },
  h("thead", null, h("tr", null, rows[0].map((c) => h("th", null, c)))),
  h("tbody", null, rows.slice(1).map((r) => h("tr", null, r.map((c, i) => h(i === 0 ? "th" : "td", { scope: i === 0 ? "row" : null }, c)))))));

export default function architecture({ loggedIn }) {
  const flowRow = (steps) => h("ol", { class: "archflow" }, steps.map((s) => h("li", null, s)));
  return h("div", null,
    h("header", { class: "top" }, h("a", { class: "brand", href: "#" }, brandGlyph(), h("span", null, "Home", h("b", null, "Match"))),
      h("div", { class: "tools" }, h("a", { class: "btn ghost sm", href: "#" }, loggedIn ? "Back to the app" : "Back to home"))),
    h("main", { class: "archpage" },
      h("h1", { class: "page-title" }, "How HomeMatch is built"),
      h("p", { class: "muted", style: "max-width:60ch" }, "The design choices behind the platform, in plain English. Each section says whether it is already working in this project or needs setup."),
      h("nav", { class: "chips", "aria-label": "Sections" }, SECTIONS.map((s) => h("a", { class: "chip", href: "#/architecture", onClick: (e) => { e.preventDefault(); document.getElementById(s.id)?.scrollIntoView({ behavior: "smooth" }); } }, s.title.split(":")[0]))),
      SECTIONS.map((s) => h("section", { class: "card stack", id: s.id, style: "margin-top:1.2rem" },
        h("div", { class: "row sp" }, h("h2", { style: "margin:0" }, s.title), s.status ? h("span", { class: "badge " + STATUS[s.status][0] }, STATUS[s.status][1]) : null),
        s.lead ? h("p", { class: "muted" }, s.lead) : null,
        s.flow ? flowRow(s.flow) : null,
        s.table ? table(s.table) : null,
        s.points ? h("dl", { class: "arch-points" }, s.points.map(([t, d]) => [h("dt", null, t), h("dd", null, d)])) : null,
        s.note ? h("p", { class: "muted" }, s.note) : null))));
}
