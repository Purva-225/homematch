import { h, icon, brandGlyph, field, select, modal, money, toast, cap, tilt, SKILL_ICON, SKILL_TINT, SKILL_NAME, SKILL_SUB } from "../ui.js";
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
      out.textContent = money(r.salary) + " / month"; sub.textContent = `${exp.value} years of experience · typical range ${money(r.low)} to ${money(r.high)}`; } catch { /* offline */ }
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
      h("p", { class: "muted", style: "margin-top:2.4rem;text-align:center" }, "HomeMatch · Verified domestic help across Maharashtra · ", h("a", { href: "#/architecture" }, "How it is built"))));
}

function authDialog(mode, onAuth) {
  let role = mode === "register-worker" ? "worker" : "customer", reg = mode !== "login";
  const box = h("div"), err = h("p", { class: "badge bad", hidden: true, role: "alert" });
  let dlg;
  const draw = () => {
    const f = {};
    const inp = (k, label, type = "text", extra = {}) => (f[k] = h("input", { type, name: k, autocomplete: extra.ac || "off", required: extra.req !== false, ...extra }), field(label, f[k]));
    const cityS = select(Object.keys(S.meta.areas), "Pune"), areaS = select(S.meta.areas.Pune, "Kothrud");
    cityS.addEventListener("change", () => areaS.replaceChildren(...S.meta.areas[cityS.value].map((a) => h("option", { value: a }, a))));
    const sk = select(S.meta.skills, "maid"), shift = select(S.meta.shifts, "fullday");
    const form = h("form", { class: "stack", onSubmit: async (e) => {
      e.preventDefault(); err.hidden = true;
      const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value]));
      try {
        const r = reg ? await post("/auth/register", { ...body, role, city: cityS.value, area: areaS.value, skill: sk.value, shift: shift.value }) : await post("/auth/login", body);
        dlg.close(); toast(`Welcome, ${r.user.name.split(" ")[0]}!`); onAuth(r.user);
      } catch (x) { err.textContent = x.message; err.hidden = false; }
    } },
      reg ? h("div", { class: "chips", role: "group", "aria-label": "I am a" }, ["customer", "worker"].map((r) =>
        h("button", { type: "button", class: "chip", "aria-pressed": role === r, onClick: () => { role = r; draw(); } }, r === "customer" ? "I need help at home" : "I am a worker"))) : null,
      reg ? inp("name", "Full name", "text", { ac: "name" }) : null,
      inp("email", "Email", "email", { ac: "email" }), inp("password", "Password (6+ characters)", "password", { ac: reg ? "new-password" : "current-password", minlength: 6 }),
      reg ? inp("phone", "Phone (shared only after a booking is active)", "tel", { ac: "tel", req: false }) : null,
      reg ? h("div", { class: "fields" }, field("City", cityS), field("Area", areaS)) : null,
      reg && role === "worker" ? h("div", { class: "fields" }, field("Work", sk), field("Shift", shift), inp("experience", "Years of experience", "number", { min: 0, max: 40, value: 1 }), inp("expected_salary", "Expected salary per month (optional)", "number", { min: 1000, req: false })) : null,
      err, h("button", { class: "btn", type: "submit" }, reg ? "Create account" : "Log in"),
      S.meta.oauth ? h("a", { class: "btn ghost", href: `/api/auth/oauth/google/start?role=${role}` }, "Continue with Google") : null,
      h("p", { class: "muted" }, reg ? "Already have an account? " : "New here? ", h("a", { href: "#", onClick: (e) => { e.preventDefault(); reg = !reg; draw(); } }, reg ? "Log in" : "Sign up")));
    box.replaceChildren(form);
    dlg.el.querySelector("h2").textContent = reg ? "Create your account" : "Welcome back";
  };
  dlg = modal("", box); draw();
}
