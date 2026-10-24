import { h, icon, brandGlyph, field, select, modal, money, toast, cap, SKILL_ICON } from "../ui.js";
import { get, post } from "../api.js";
import { S } from "../state.js";

export default function landing({ onAuth }) {
  const stats = h("div", { class: "ticker" });
  get("/stats").then((s) => stats.replaceChildren(
    ...[[s.workers, "workers listed"], [s.verified, "ID-verified"], [s.cities, "cities"], [s.bookings, "bookings made"]].map(([v, l]) =>
      h("div", { class: "figure" }, v, h("small", { class: "muted" }, l))))).catch(() => {});

  // live salary estimator (public endpoint) = the ML model, made tangible
  const sk = select(S.meta.skills, "cook"), city = select(Object.keys(S.meta.areas), "Pune");
  const exp = h("input", { type: "range", min: 0, max: 20, value: 4, "aria-label": "Years of experience" });
  const out = h("div", { class: "figure" }, "…"), sub = h("small", { class: "muted", style: "display:block;margin-top:.4rem" });
  let t;
  const run = () => { clearTimeout(t); t = setTimeout(async () => {
    try { const r = await get(`/estimate?skill=${sk.value}&city=${city.value}&experience=${exp.value}&rating=4.2`);
      out.textContent = money(r.salary) + " / month"; sub.textContent = `${exp.value} years experience · typical range ${money(r.low)} – ${money(r.high)}`; } catch { /* offline */ }
  }, 120); };
  [sk, city, exp].forEach((e) => e.addEventListener("input", run)); run();

  const open = (mode) => authDialog(mode, onAuth);
  return h("div", null,
    h("header", { class: "top" }, h("a", { class: "brand", href: "#" }, brandGlyph(), "HomeMatch"),
      h("div", { class: "tools" }, h("button", { class: "btn ghost sm", style: "color:#f6f0e4;border-color:#f6f0e44d", onClick: () => open("login") }, "Log in"),
        h("button", { class: "btn gold sm", onClick: () => open("register") }, "Sign up"))),
    h("main", null,
      h("section", { class: "hero" },
        h("div", null, h("h1", null, "Ghar ke kaam ke liye ", h("em", null, "bharosemand"), " help."),
          h("p", { class: "big" }, "Verified maids, cooks, drivers and babysitters near you. Fair salaries, protected payments, and a fair queue when many families want the same person."),
          h("div", { class: "row" }, h("button", { class: "btn gold", onClick: () => open("register") }, "Find help"), h("button", { class: "btn ghost", onClick: () => open("register-worker") }, "I'm looking for work")),
          stats),
        h("div", { class: "card" }, h("h3", null, "What should I pay?"), h("p", { class: "muted" }, "Our model learns from thousands of listings. Try it."),
          h("div", { class: "fields" }, field("Work", sk), field("City", city)), h("div", { style: "margin:.8rem 0" }, field("Experience", exp)), out, sub)),
      h("section", { class: "grid g3 how", "aria-label": "How it works" },
        h("div", { class: "card" }, h("h3", null, "Search by what matters"), "Skill, area, shift and budget. We rank by distance, salary fit, rating and experience, and show the chance a worker will say yes."),
        h("div", { class: "card" }, h("h3", null, "Pay safely"), "Money stays held until you confirm the work. If something goes wrong, support can refund or split it."),
        h("div", { class: "card" }, h("h3", null, "Fair when it's busy"), "Many families asking for one worker? Requests line up in order. The worker chooses, and nobody is double-booked.")),
      h("p", { class: "muted", style: "margin-top:2rem;text-align:center" }, "Made in Maharashtra · ", h("a", { href: "#", onClick: (e) => { e.preventDefault(); open("login"); } }, "Log in"))));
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
        h("button", { type: "button", class: "chip", "aria-pressed": role === r, onClick: () => { role = r; draw(); } }, r === "customer" ? "I need help at home" : "I'm a worker"))) : null,
      reg ? inp("name", "Full name", "text", { ac: "name" }) : null,
      inp("email", "Email", "email", { ac: "email" }), inp("password", "Password (6+ characters)", "password", { ac: reg ? "new-password" : "current-password", minlength: 6 }),
      reg ? inp("phone", "Phone (shared only after booking is active)", "tel", { ac: "tel", req: false }) : null,
      reg ? h("div", { class: "fields" }, field("City", cityS), field("Area", areaS)) : null,
      reg && role === "worker" ? h("div", { class: "fields" }, field("Work", sk), field("Shift", shift), inp("experience", "Years of experience", "number", { min: 0, max: 40, value: 1 }), inp("expected_salary", "Expected salary / month (optional)", "number", { min: 1000, req: false })) : null,
      err, h("button", { class: "btn gold", type: "submit" }, reg ? "Create account" : "Log in"),
      h("p", { class: "muted" }, reg ? "Already have an account? " : "New here? ", h("a", { href: "#", onClick: (e) => { e.preventDefault(); reg = !reg; draw(); } }, reg ? "Log in" : "Sign up")),
      S.meta.demo && !reg ? h("div", null, h("small", { class: "muted" }, "Try a demo account:"), h("div", { class: "chips" },
        [["Customer", "customer1@demo.in", "demo123"], ["Worker", "worker1@demo.in", "demo123"], ["Admin", "admin@homematch.in", "Admin@123"]].map(([l, e, p]) =>
          h("button", { type: "button", class: "chip", onClick: () => { f.email.value = e; f.password.value = p; form.requestSubmit(); } }, l)))) : null);
    box.replaceChildren(form);
    dlg.el.querySelector("h2").textContent = reg ? "Create your account" : "Welcome back";
  };
  dlg = modal("", box); draw();
}
