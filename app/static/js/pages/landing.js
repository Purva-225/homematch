import { h, icon, brandGlyph, field, select, modal, money, toast, cap, tilt, passwordRules, SKILL_ICON, SKILL_TINT, SKILL_NAME, SKILL_SUB } from "../ui.js";
import { get, post } from "../api.js";
import { S } from "../state.js";

const HOUSE = `<svg class="house" viewBox="0 0 400 400" role="img" aria-label="Illustration of a home"><defs>
<linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ff2e93"/><stop offset="1" stop-color="#5b3df5"/></linearGradient>
<linearGradient id="g2" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ff5fb0"/><stop offset="1" stop-color="#e0187a"/></linearGradient></defs>
<circle cx="200" cy="205" r="178" fill="url(#g1)" opacity=".92"/><circle cx="200" cy="205" r="196" fill="none" stroke="#fff" stroke-opacity=".16" stroke-width="2"/>
<ellipse cx="200" cy="322" rx="132" ry="14" fill="#0a0f2e" opacity=".28"/>
<rect x="272" y="120" width="24" height="52" rx="4" fill="#fff"/><rect x="108" y="190" width="184" height="132" rx="16" fill="#fff"/>
<path d="M84 202 200 106l116 96z" fill="url(#g2)"/><rect x="176" y="236" width="48" height="86" rx="10" fill="#14183a"/><circle cx="214" cy="282" r="4" fill="#ffc766"/>
<rect x="126" y="220" width="40" height="40" rx="8" fill="#ffe3f1"/><rect x="234" y="220" width="40" height="40" rx="8" fill="#ffe3f1"/>
<path d="M146 232v16M138 240h16M254 232v16M246 240h16" stroke="#ff2e93" stroke-width="3" stroke-linecap="round"/>
<path d="M200 168c-9-10-24-2-17 9 3 6 17 15 17 15s14-9 17-15c7-11-8-19-17-9z" fill="#fff"/>
<path d="M70 120l5 12 12 5-12 5-5 12-5-12-12-5 12-5zM338 258l4 9 9 4-9 4-4 9-4-9-9-4 9-4z" fill="#fff" opacity=".85"/></svg>`;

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

  const stats = h("div", { class: "ticker" });
  get("/stats").then((s) => stats.replaceChildren(
    ...[[s.workers, "workers listed"], [s.verified, "ID verified"], [s.cities, "cities"], [s.bookings, "bookings made"]].map(([v, l]) =>
      h("div", { class: "figure" }, v, h("small", { class: "muted", style: "color:var(--page-muted)" }, l))))).catch(() => {});

  const city = select(Object.keys(S.meta.areas), "Pune", { "aria-label": "City" }), skill = select(S.meta.skills.map((s) => [s, SKILL_NAME[s]]), "maid", { "aria-label": "Service" });
  const art = h("div", { class: "art" }); art.innerHTML = HOUSE;
  art.append(
    h("div", { class: "float f1" }, icon("shield"), h("span", null, h("b", null, "Verified profiles"), h("small", null, "ID checked by our team"))),
    h("div", { class: "float f2" }, icon("lock"), h("span", null, h("b", null, "Secure payments"), h("small", null, "Held until work is done"))),
    h("div", { class: "float f3" }, icon("users"), h("span", null, h("b", null, "Fair queue"), h("small", null, "First request is served first"))));

  // salary estimator (the ML model, public endpoint)
  const sk = select(S.meta.skills.map((s) => [s, SKILL_NAME[s]]), "cook"), cs = select(Object.keys(S.meta.areas), "Pune");
  const exp = h("input", { type: "range", min: 0, max: 20, value: 4, "aria-label": "Years of experience" });
  const out = h("div", { class: "figure" }, "…"), sub = h("small", { class: "muted", style: "display:block;margin-top:.4rem" });
  let t;
  const run = () => { clearTimeout(t); t = setTimeout(async () => {
    try { const r = await get(`/estimate?skill=${sk.value}&city=${cs.value}&experience=${exp.value}&rating=4.2`);
      out.textContent = money(r.salary) + " / month"; sub.replaceChildren(`${exp.value} years of experience · typical range ${money(r.low)} to ${money(r.high)} · best of 6 models. `, h("a", { href: "#/ml" }, "How is this calculated?")); } catch { /* offline */ }
  }, 120); };
  [sk, cs, exp].forEach((e) => e.addEventListener("input", run)); run();

  const feat = (ic, t1, t2) => h("div", { class: "feat" }, h("div", { class: "ico" }, icon(ic)), h("div", null, h("b", null, t1), h("span", null, t2)));
  const go = (id) => (e) => { e.preventDefault(); document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }); };

  return h("div", null,
    h("header", { class: "top" }, h("a", { class: "brand", href: "#" }, brandGlyph(), h("span", null, "Home", h("b", null, "Match"))),
      h("nav", { class: "nav", "aria-label": "Main" }, h("a", { href: "#", "aria-current": "page" }, "Home"), h("a", { href: "#find", onClick: (e) => { e.preventDefault(); search("maid", "Pune"); } }, "Find Workers"),
        h("a", { href: "#workers", onClick: (e) => { e.preventDefault(); open("register-worker"); } }, "For Workers"), h("a", { href: "#about", onClick: go("about") }, "About"), h("a", { href: "#/architecture" }, "How it works")),
      h("div", { class: "tools" }, h("button", { class: "btn ghost sm", onClick: () => open("login") }, "Log In"), h("button", { class: "btn sm", onClick: () => open("register") }, "Sign Up"))),
    h("main", null,
      h("section", { class: "hero" },
        h("div", null, h("h1", null, "Trusted Domestic Help, ", h("span", { class: "pink" }, "Just Around the Corner")),
          h("p", { class: "lead" }, "Connect with verified, skilled and reliable domestic workers in your area. Make your home, your better home."),
          h("div", { class: "trust" },
            [["shield", "Verified profiles", "ID checked"], ["star", "Real reviews", "From real families"], ["lock", "Secure payments", "Held until done"], ["clock", "Fair queue", "First come, first served"]].map(([ic, a, b]) =>
              h("div", null, h("span", { class: "ico" }, icon(ic)), h("span", null, a, h("br"), h("span", { style: "color:var(--page-muted);font-weight:400" }, b))))),
          h("form", { class: "searchbar", onSubmit: (e) => { e.preventDefault(); search(skill.value, city.value); } },
            city, skill, h("button", { class: "btn", type: "submit" }, icon("search"), "Search")),
          stats),
        art),
      h("section", { class: "cats", "aria-label": "Popular services" }, S.meta.skills.map((s) =>
        tilt(h("button", { class: "cat", onClick: () => search(s, city.value) }, h("i", { style: `--c:${SKILL_TINT[s]}` }, SKILL_ICON[s]), SKILL_NAME[s], h("small", null, SKILL_SUB[s]))), { max: 14, shift: 5 })),
      h("section", { class: "aibox", id: "about" },
        h("div", null, h("h2", { style: "font-size:1.9rem" }, "Smarter Matching with ", h("span", { class: "pink" }, "AI")),
          h("p", { class: "muted", style: "color:var(--page-muted)" }, "Our models rank workers for you and tell you what a fair price looks like."),
          feat("pin", "Location intelligence", "Finds workers close to your area using real distance."),
          feat("spark", "Skill matching", "Ranks by skill, experience and rating for your needs."),
          feat("wallet", "Salary compatibility", "Shows a fair salary and the chance a worker accepts your offer."),
          feat("shield", "Trust score", "Built from ratings, completed jobs and ID verification.")),
        tilt(h("div", { class: "card stack" }, h("h3", null, "What should I pay?"), h("p", { class: "muted" }, "Try our salary model."),
          h("div", { class: "fields" }, field("Work", sk), field("City", cs)), field("Experience", exp), out, sub))),
      h("section", { class: "grid g3 how", style: "margin-top:2.4rem", "aria-label": "How it works" },
        h("div", { class: "card" }, h("h3", null, "Search by what matters"), h("p", { class: "muted" }, "Skill, area, shift and budget. See the match score and the chance a worker will say yes.")),
        h("div", { class: "card" }, h("h3", null, "Pay safely"), h("p", { class: "muted" }, "Money stays held until you confirm the work. If something goes wrong, support can refund or split it.")),
        h("div", { class: "card" }, h("h3", null, "Fair when it is busy"), h("p", { class: "muted" }, "Many families want the same worker? Requests line up in order. The worker chooses, and nobody is double-booked."))),
      h("p", { class: "muted", style: "margin-top:2.4rem;text-align:center" }, "HomeMatch · Verified domestic help across Maharashtra · ", h("a", { href: "#/architecture" }, "How it is built"), " · ", h("a", { href: "#/ml" }, "How our pricing AI works"))));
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
    const sk = select(S.meta.skills, "maid"), shift = select(S.meta.shifts, "fullday");
    const emailField = inp(f, "email", "Email", "email", { ac: "email", value: startEmail });
    const pwField = inp(f, "password", reg ? "Create a password" : "Password", "password", { ac: reg ? "new-password" : "current-password" });
    const rules = reg ? passwordRules(f.password, () => f.email.value) : null;
    const fg = h("a", { href: "#", class: "forgot-link", hidden: true, onClick: (e) => { e.preventDefault(); startEmail = f.email.value; recover = { step: "request", email: f.email.value, channel: "email", wait: 0 }; view = "forgot"; draw(); } }, "Forgot your password? Reset it");
    const form = h("form", { class: "stack", onSubmit: async (e) => {
      e.preventDefault(); err.hidden = true;
      if (rules && !rules.ok()) { fail(new Error("Please meet every password rule below.")); return; }
      const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value]));
      try {
        const r = reg ? await post("/auth/register", { ...body, role, city: cityS.value, area: areaS.value, skill: sk.value, shift: shift.value }) : await post("/auth/login", body);
        dlg.close(); toast(`Welcome, ${r.user.name.split(" ")[0]}!`); onAuth(r.user);
      } catch (x) { fail(x); if (!reg) fg.hidden = false; }
    } },
      reg ? h("div", { class: "chips", role: "group", "aria-label": "I am a" }, ["customer", "worker"].map((r) =>
        h("button", { type: "button", class: "chip", "aria-pressed": role === r, onClick: () => { role = r; draw(); } }, r === "customer" ? "I need help at home" : "I am a worker"))) : null,
      reg ? inp(f, "name", "Full name", "text", { ac: "name" }) : null,
      emailField, pwField, rules ? rules.el : null,
      fg,
      reg ? inp(f, "phone", "Phone (shared only after a booking is active)", "tel", { ac: "tel", req: false }) : null,
      reg ? h("div", { class: "fields" }, field("City", cityS), field("Area", areaS)) : null,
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
