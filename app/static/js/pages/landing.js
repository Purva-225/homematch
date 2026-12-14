import { h, icon, brandGlyph, field, select, modal, money, toast, cap, tilt, passwordRules, SKILL_ICON, SKILL_TINT, SKILL_NAME, SKILL_SUB } from "../ui.js";
import { get, post } from "../api.js";
import { S } from "../state.js";

const HOUSE = `<svg class="house" viewBox="0 0 400 400" role="img" aria-label="Illustration of a home"><defs>
<linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#a8703f"/><stop offset="1" stop-color="#7a4c2c"/></linearGradient>
<linearGradient id="g2" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#b98052"/><stop offset="1" stop-color="#8b5a36"/></linearGradient></defs>
<circle cx="200" cy="205" r="178" fill="url(#g1)" opacity=".92"/><circle cx="200" cy="205" r="196" fill="none" stroke="#fff" stroke-opacity=".16" stroke-width="2"/>
<ellipse cx="200" cy="322" rx="132" ry="14" fill="#33200f" opacity=".28"/>
<rect x="272" y="120" width="24" height="52" rx="4" fill="#fff"/><rect x="108" y="190" width="184" height="132" rx="16" fill="#fff"/>
<path d="M84 202 200 106l116 96z" fill="url(#g2)"/><rect x="176" y="236" width="48" height="86" rx="10" fill="#2b1b11"/><circle cx="214" cy="282" r="4" fill="#ffc766"/>
<rect x="126" y="220" width="40" height="40" rx="8" fill="#f6ebe0"/><rect x="234" y="220" width="40" height="40" rx="8" fill="#f6ebe0"/>
<path d="M146 232v16M138 240h16M254 232v16M246 240h16" stroke="#8b5a36" stroke-width="3" stroke-linecap="round"/>
<path d="M200 168c-9-10-24-2-17 9 3 6 17 15 17 15s14-9 17-15c7-11-8-19-17-9z" fill="#fff"/>
<path d="M70 120l5 12 12 5-12 5-5 12-5-12-12-5 12-5zM338 258l4 9 9 4-9 4-4 9-4-9-9-4 9-4z" fill="#fff" opacity=".85"/></svg>`;

const band = (cls, ...kids) => {
  const attrs = kids[0] && !kids[0].nodeType && typeof kids[0] === "object" && !Array.isArray(kids[0]) ? kids.shift() : {};
  return h("section", { class: "band " + cls, ...attrs }, h("div", { class: "in" }, ...kids));
};
const title = (t, sub, light) => h("div", { class: "ttl" }, h("h2", { class: "titled" + (light ? " light" : "") }, t), sub ? h("p", { class: light ? "sub light" : "sub muted" }, sub) : null);

export default function landing({ onAuth }) {
  const open = (mode) => authDialog(mode, onAuth);
  const AUTH_MSG = { failed: "Sign-in did not work. Please try again.", exists: "An account with this email already exists. Log in with your password, or use Forgot password.",
    noemail: "That account did not share an email address, so we could not sign you in." };
  const am = /[?&]auth=(\w+)/.exec(location.hash);
  if (am) { history.replaceState(null, "", "#/"); setTimeout(() => toast(AUTH_MSG[am[1]] || AUTH_MSG.failed, true), 400); }
  const search = (skill, city) => {
    try { sessionStorage.setItem("hm-find", JSON.stringify({ skill, city, area: "" })); sessionStorage.setItem("hm-landing", "1"); } catch { /* ignore */ }
    toast("Create a free account to see workers near you.");
    open("register");
  };

  const city = select(Object.keys(S.meta.areas), "Pune", { "aria-label": "City" }), skill = select(S.meta.skills.map((s) => [s, SKILL_NAME[s]]), "maid", { "aria-label": "Service" });
  const art = h("div", { class: "art" }); art.innerHTML = HOUSE;

  // salary estimator
  const sk = select(S.meta.skills.map((s) => [s, SKILL_NAME[s]]), "cook"), cs = select(Object.keys(S.meta.areas), "Pune");
  const exp = h("input", { type: "range", min: 0, max: 20, value: 4, "aria-label": "Years of experience" });
  const out = h("div", { class: "figure" }, "…"), sub = h("small", { class: "muted", style: "display:block;margin-top:.4rem" });
  let t;
  const run = () => { clearTimeout(t); t = setTimeout(async () => {
    try { const r = await get(`/estimate?skill=${sk.value}&city=${cs.value}&experience=${exp.value}&rating=4.2`);
      out.textContent = money(r.salary) + " / month"; sub.textContent = `${exp.value} years of experience · typical range ${money(r.low)} to ${money(r.high)}`; } catch { /* offline */ }
  }, 120); };
  [sk, cs, exp].forEach((e) => e.addEventListener("input", run)); run();

  const go = (id) => (e) => { e.preventDefault(); document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }); };

  return h("div", null,
    h("header", { class: "top" }, h("a", { class: "brand", href: "#" }, brandGlyph(), h("span", null, "Home", h("b", null, "Match"))),
      h("nav", { class: "nav", "aria-label": "Main" }, h("a", { href: "#", "aria-current": "page" }, "Home"), h("a", { href: "#find", onClick: (e) => { e.preventDefault(); search("maid", "Pune"); } }, "Find Workers"),
        h("a", { href: "#workers", onClick: (e) => { e.preventDefault(); open("register-worker"); } }, "For Workers"), h("a", { href: "#how", onClick: go("how") }, "How it works")),
      h("div", { class: "tools" }, h("button", { class: "btn ghost sm", onClick: () => open("login") }, "Log In"), h("button", { class: "btn sm", onClick: () => open("register") }, "Sign Up"))),
    h("main", { class: "wide" },
      band("navy hero-band", h("div", { class: "hero" },
        h("div", null, h("span", { class: "pill" }, "Verified domestic help"), h("h1", null, "Trusted Domestic Help, ", h("span", { class: "hl" }, "Just Around the Corner")),
          h("p", { class: "lead" }, "Find verified, reliable domestic workers in your area, hire them in minutes and pay safely."),
          h("form", { class: "searchbar", onSubmit: (e) => { e.preventDefault(); search(skill.value, city.value); } },
            city, skill, h("button", { class: "btn", type: "submit" }, icon("search"), "Search")),
          h("p", { class: "quiet" }, "Verified profiles · Real reviews · Secure payments")),
        art)),
      h("section", { class: "strip" }, h("div", { class: "in strip-row" },
        [["shield", "Identity-verified workers"], ["spark", "Skill and area matching"], ["lock", "Secure payments"], ["users", "Fair first-come queue"]].map(([ic, t]) => h("div", null, icon(ic), t)))),
      band("", title("Why choose HomeMatch", "Trusting someone with your home is a big decision. That is why every profile is checked and every payment is protected."),
        h("div", { class: "why" }, [
          ["shield", "Verified profiles", "Workers share an ID that our team checks before they get a verified badge."],
          ["clock", "Quick hiring", "Search, send a request and hear back from the worker, often the same day."],
          ["lock", "Safe payments", "Your money is held until you confirm the work is done."],
          ["users", "Fair queue", "Requests are answered in order, so nobody is double-booked."],
        ].map(([ic, t, d]) => h("div", { class: "wcard" }, h("span", { class: "wico" }, icon(ic)), h("h3", null, t), h("p", { class: "muted" }, d))))),
      band("navy", title("Services we offer", "Choose the kind of help you need.", true),
        h("div", { class: "svc" }, S.meta.skills.map((s) =>
          h("button", { class: "svc-card", onClick: () => search(s, city.value) }, h("i", null, SKILL_ICON[s]), h("b", null, SKILL_NAME[s]), h("span", null, SKILL_SUB[s]), h("em", null, "Find a " + SKILL_NAME[s].toLowerCase() + " \u2192"))))),
      band("", { id: "price" }, title("Not sure what to pay?", "Get a fair monthly price for the work, the city and the experience you need."),
        h("div", { class: "card stack estimator" }, h("div", { class: "fields" }, field("Work", sk), field("City", cs)), field("Experience", exp), out, sub)),
      band("sky", { id: "how" }, title("How it works", "Three simple steps from search to a helping hand at home."),
        h("div", { class: "steps3 rings" }, [
          ["1", "Discover", "Search by work, area and shift to see verified workers near you."],
          ["2", "Hire", "Send a request, agree the pay and keep your money safe until the work is done."],
          ["3", "Relax", "Your worker arrives. Confirm the work, pay and leave a review."],
        ].map(([n, t, d]) => h("div", null, h("span", { class: "num" }, n), h("h3", null, t), h("p", { class: "muted" }, d)))),
        h("div", { style: "text-align:center;margin-top:2.4rem" }, h("button", { class: "btn lg", onClick: () => open("register") }, "Find my worker"))),
      band("navy", h("h2", { class: "titled light" }, icon("home"), "Built with"),
        h("div", { class: "techs dark" }, ["Python", "Flask", "SQLAlchemy", "MySQL", "NumPy", "JavaScript", "HTML5", "CSS3", "AWS"].map((t) => h("span", null, t)))),
      h("section", { class: "endcta" }, h("div", { class: "in" },
        h("h2", null, "Ready to find help at home?"), h("p", null, "Join free. It takes a minute."),
        h("div", { class: "row", style: "justify-content:center;gap:.8rem;flex-wrap:wrap" }, h("button", { class: "btn light", onClick: () => open("register") }, "Get Started"),
          h("button", { class: "btn deep", onClick: () => open("login") }, "Log In"))))),
    h("footer", { class: "foot" }, h("div", { class: "in foot-row" }, h("b", null, "HomeMatch"), h("span", null, "Verified domestic help across Maharashtra"))));
}

const PROVIDER_NAME = { google: "Google", facebook: "Facebook" };

function authDialog(mode, onAuth, startEmail = "") {
  let role = mode === "register-worker" ? "worker" : "customer", reg = mode !== "login", view = mode === "forgot" ? "forgot" : "auth";
  let recover = { step: "request", email: startEmail, channel: "email", wait: 0 }, timer = 0;
  const box = h("div"), err = h("p", { class: "badge bad", hidden: true, role: "alert" });
  let dlg;
  const title = (t) => { dlg.el.querySelector("h2").textContent = t; };
  const fail = (x) => { err.textContent = x.message; err.hidden = false; };
  const draw = () => { clearInterval(timer); err.hidden = true; if (view === "auth") drawAuth(); else drawRecover(); };
  const inp = (f, k, label, type = "text", extra = {}) => (f[k] = h("input", { type, name: k, autocomplete: extra.ac || "off", required: extra.req !== false, ...extra }), field(label, f[k]));

  const social = () => (S.meta.oauth && S.meta.oauth.length ? h("div", { class: "stack", style: "gap:.5rem" },
    h("p", { class: "muted divider" }, "or continue with"),
    h("div", { class: "row", style: "gap:.5rem" }, S.meta.oauth.map((p) => h("a", { class: "btn ghost", style: "flex:1", href: `/api/auth/oauth/${p}/start?role=${role}` }, PROVIDER_NAME[p] || p)))) : null);

  function drawAuth() {
    const f = {};
    const cityS = select(Object.keys(S.meta.areas), "Pune"), areaS = select(S.meta.areas.Pune, "Kothrud");
    cityS.addEventListener("change", () => areaS.replaceChildren(...S.meta.areas[cityS.value].map((a) => h("option", { value: a }, a))));
    const sk = select(S.meta.skills, "maid"), shift = select(S.meta.shifts, "fullday"), jobT = select(Object.entries(S.meta.job_types), "full"), socI = h("input", { maxlength: 80, placeholder: "e.g. Skyline Heights" });
    const emailField = inp(f, "email", "Email", "email", { ac: "email", value: startEmail });
    const pwField = inp(f, "password", reg ? "Create a password" : "Password", "password", { ac: reg ? "new-password" : "current-password" });
    const rules = reg ? passwordRules(f.password, () => f.email.value) : null;
    const fg = h("a", { href: "#", class: "forgot-link", hidden: true, onClick: (e) => { e.preventDefault(); startEmail = f.email.value; recover = { step: "request", email: f.email.value, channel: "email", wait: 0 }; view = "forgot"; draw(); } }, "Forgot your password? Reset it");
    const form = h("form", { class: "stack", onSubmit: async (e) => {
      e.preventDefault(); err.hidden = true;
      if (rules && !rules.ok()) { fail(new Error("Please meet every password rule below.")); return; }
      const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value]));
      try {
        const r = reg ? await post("/auth/register", { ...body, role, city: cityS.value, area: areaS.value, skill: sk.value, shift: shift.value, job_type: jobT.value, society: socI.value }) : await post("/auth/login", body);
        dlg.close(); toast(`Welcome, ${r.user.name.split(" ")[0]}!`); onAuth(r.user);
      } catch (x) { fail(x); if (!reg) fg.hidden = false; }
    } },
      reg ? h("div", { class: "chips", role: "group", "aria-label": "I am a" }, ["customer", "worker"].map((r) =>
        h("button", { type: "button", class: "chip", "aria-pressed": role === r, onClick: () => { role = r; draw(); } }, r === "customer" ? "I need help at home" : "I am a worker"))) : null,
      reg ? inp(f, "name", "Full name", "text", { ac: "name" }) : null,
      emailField, pwField, rules ? rules.el : null,
      fg,
      reg ? inp(f, "phone", role === "worker" ? "Mobile number" : "Phone (shared only after a booking is active)", "tel", { ac: "tel", req: role === "worker" }) : null,
      reg ? h("div", { class: "fields" }, field("City", cityS), field("Area", areaS)) : null,
      reg && role === "worker" ? h("div", { class: "fields" }, inp(f, "dob", "Date of birth", "date"), field("Job type", jobT), field("Apartment you live in (optional)", socI)) : null,
      reg && role === "worker" ? h("div", { class: "fields" }, field("Work", sk), field("Shift", shift), inp(f, "experience", "Years of experience", "number", { min: 0, max: 40, value: 1 }), inp(f, "expected_salary", "Expected salary per month (optional)", "number", { min: 1000, req: false })) : null,
      err, h("button", { class: "btn", type: "submit" }, reg ? "Create account" : "Log in"),
      social(),
      h("p", { class: "muted" }, reg ? "Already have an account? " : "New here? ", h("a", { href: "#", onClick: (e) => { e.preventDefault(); reg = !reg; draw(); } }, reg ? "Log in" : "Sign up")));
    box.replaceChildren(form);
    title(reg ? "Create your account" : "Welcome back");
  }

  function drawRecover() {
    const f = {};
    if (recover.step === "request") {
      title("Forgot your password?");
      const chan = (v, label) => h("button", { type: "button", class: "chip", "aria-pressed": recover.channel === v, onClick: () => { recover.channel = v; draw(); } }, label);
      box.replaceChildren(h("form", { class: "stack", onSubmit: async (e) => {
        e.preventDefault(); err.hidden = true;
        recover.email = f.email.value.trim();
        try {
          const r = await post("/auth/forgot", { email: recover.email, channel: recover.channel });
          recover.step = "verify"; recover.wait = r.resend_after || 30; draw();
        } catch (x) { fail(x); }
      } },
        h("p", { class: "muted" }, "Enter the email you signed up with. We will send a 6-digit code. It works for 5 minutes."),
        inp(f, "email", "Email", "email", { ac: "email", value: recover.email }),
        h("div", { class: "chips", role: "group", "aria-label": "Send the code by" }, chan("email", "Send to my email"), chan("sms", "Send SMS to my phone")),
        err, h("button", { class: "btn", type: "submit" }, "Send code"), social(),
        h("a", { href: "#", class: "forgot-link", onClick: (e) => { e.preventDefault(); view = "auth"; reg = false; draw(); } }, "Back to log in")));
      return;
    }
    if (recover.step === "verify") {
      title("Enter your code");
      const codeField = inp(f, "otp", "6-digit code", "text", { inputmode: "numeric", pattern: "[0-9]{6}", maxlength: 6, ac: "one-time-code", class: "otp", placeholder: "••••••" });
      const resend = h("button", { type: "button", class: "btn ghost sm" }, "Resend code");
      const tick = () => { resend.disabled = recover.wait > 0; resend.textContent = recover.wait > 0 ? `Resend code in ${recover.wait}s` : "Resend code"; };
      tick(); timer = setInterval(() => { if (recover.wait > 0) { recover.wait -= 1; tick(); } }, 1000);
      resend.addEventListener("click", async () => {
        err.hidden = true; resend.disabled = true;
        try { const r = await post("/auth/forgot", { email: recover.email, channel: recover.channel }); recover.wait = r.resend_after || 30; f.otp.value = ""; toast("A new code was sent. The old one no longer works."); }
        catch (x) { recover.wait = (x.data && x.data.retry_after) || 30; fail(x); }
        tick();
      });
      box.replaceChildren(h("form", { class: "stack", onSubmit: async (e) => {
        e.preventDefault(); err.hidden = true;
        try {
          const r = await post("/auth/verify-otp", { email: recover.email, otp: f.otp.value.trim() });
          recover.ticket = r.ticket; recover.step = "confirm"; draw();
        } catch (x) {
          fail(x);
          if (x.data && x.data.code === "locked") { f.otp.value = ""; }
        }
      } },
        h("p", { class: "muted" }, `If an account exists for ${recover.email}, we sent a 6-digit code to its email or phone. It expires in 5 minutes and you have 3 tries.`),
        codeField, err,
        h("button", { class: "btn", type: "submit" }, "Verify code"),
        h("div", { class: "row sp" }, resend, h("a", { href: "#", class: "forgot-link", onClick: (e) => { e.preventDefault(); recover.step = "request"; draw(); } }, "Use a different email"))));
      f.otp.focus();
      return;
    }
    if (recover.step === "confirm") {
      title("Code verified");
      box.replaceChildren(h("div", { class: "stack" },
        h("p", null, "Do you want to change the password?"),
        h("p", { class: "muted" }, "If yes, then proceed."),
        h("button", { class: "btn", type: "button", onClick: () => { recover.step = "newpw"; draw(); } }, "Yes, proceed"),
        h("a", { href: "#", class: "forgot-link", onClick: (e) => { e.preventDefault(); recover.ticket = null; view = "auth"; reg = false; draw(); } }, "No, back to log in")));
      return;
    }
    if (recover.step === "newpw") {
      title("Set a new password");
      const pwField = inp(f, "pw", "New password", "password", { ac: "new-password" });
      const rules = passwordRules(f.pw, () => recover.email);
      const confirm = inp(f, "pw2", "Confirm new password", "password", { ac: "new-password" });
      box.replaceChildren(h("form", { class: "stack", onSubmit: async (e) => {
        e.preventDefault(); err.hidden = true;
        if (f.pw.value !== f.pw2.value) { fail(new Error("The two passwords do not match.")); return; }
        if (!rules.ok()) { fail(new Error("Please meet every password rule below.")); return; }
        try {
          await post("/auth/reset", { email: recover.email, ticket: recover.ticket, new_password: f.pw.value });
          recover.step = "done"; draw();
        } catch (x) { fail(x); }
      } }, pwField, rules.el, confirm, err, h("button", { class: "btn", type: "submit" }, "Reset password")));
      f.pw.focus();
      return;
    }
    title("Password changed");
    box.replaceChildren(h("div", { class: "stack" },
      h("p", null, "Your password was changed. For your safety you were signed out on all other devices."),
      h("button", { class: "btn", onClick: () => { view = "auth"; reg = false; startEmail = recover.email; draw(); } }, "Log in now")));
  }
  dlg = modal("", box, [], { auth: true }); draw();
}
