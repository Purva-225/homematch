import { h, icon, field, select, modal, money, toast, cap, figure, bar, empty, statusBadge, SKILL_ICON, skeleton } from "../ui.js";
import { get, post } from "../api.js";
import { S } from "../state.js";
import { assistantPanel, workerPlate, openWorker } from "./shared.js";

export async function home({ user }) {
  const d = await get("/customer/dashboard");
  const go = (skill) => { try { sessionStorage.setItem("hm-find", JSON.stringify({ skill })); } catch { /* ignore */ } location.hash = "#/find"; };
  return h("div", { class: "stack" },
    h("div", null, h("h1", { style: "font-size:2.2rem" }, `Namaste, ${user.name.split(" ")[0]} 👋`), h("p", { class: "muted" }, "What do you need help with today?")),
    h("div", { class: "chips" }, S.meta.skills.map((s) => h("button", { class: "chip", onClick: () => go(s) }, SKILL_ICON[s] + " " + cap(s)))),
    h("div", { class: "grid g3" }, figure(d.active, "active bookings"), figure(d.pending, "waiting for a reply"), figure(money(d.held), "held safely for you")),
    h("section", { class: "card" }, h("h2", null, "Needs your attention"),
      d.todo.length ? h("div", { class: "stack" }, d.todo.map((b) => h("a", { href: "#/bookings/" + b.id, class: "row sp", style: "text-decoration:none;color:inherit" },
        h("span", null, h("b", null, b.other.name), " · ", cap(b.skill)), statusBadge(b.status))))
        : h("div", { class: "empty" }, h("b", null, "All caught up"), "Nothing needs you right now.", h("div", { style: "margin-top:1rem" }, h("a", { class: "btn gold", href: "#/find" }, "Find a worker")))),
    assistantPanel(["Cook ki salary kitni honi chahiye?", "Payment safe kaise hai?", "Agar 2 log same maid maange to?"]));
}

export async function find({ args, user }) {
  let saved = {}; try { saved = JSON.parse(sessionStorage.getItem("hm-find") || "{}"); } catch { /* ignore */ }
  const q = { skill: "maid", city: user.city, area: "", shift: "", budget: "", verified: false, sort: "match", ...saved };
  const save = () => { try { sessionStorage.setItem("hm-find", JSON.stringify(q)); } catch { /* ignore */ } };
  const results = h("div", { class: "grid g3", "aria-live": "polite" }), count = h("p", { class: "muted" });
  const hint = h("small", { class: "muted" });
  let timer;
  const fair = async () => { try { const r = await get(`/estimate?skill=${q.skill}&city=${q.city}&experience=4&rating=4.2`); hint.textContent = `Typical ${q.skill} salary in ${q.city}: about ${money(r.salary)}`; } catch { /* ignore */ } };
  const run = async () => {
    save(); fair();
    results.replaceChildren(skeleton(3));
    const p = new URLSearchParams({ skill: q.skill, city: q.city, sort: q.sort, ...(q.area ? { area: q.area } : {}), ...(q.shift ? { shift: q.shift } : {}), ...(q.budget ? { budget: q.budget } : {}), ...(q.verified ? { verified: 1 } : {}) });
    try {
      const r = await get("/workers?" + p);
      count.textContent = `${r.total} ${q.skill}${r.total === 1 ? "" : "s"} near ${q.area || q.city}`;
      results.replaceChildren(...(r.workers.length ? r.workers.map((w) => workerPlate(w, { offer: Number(q.budget) || null, onOpen: (x) => openWorker(x.id, { offer: Number(q.budget) || null, shift: q.shift }).catch((e) => toast(e.message, true)) }))
        : [empty("No match", "Try a different area, shift or budget.")]));
    } catch (e) { results.replaceChildren(empty("Search failed", e.message)); }
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(run, 250); };
  const areaS = () => select([["", "Anywhere in " + q.city], ...S.meta.areas[q.city].map((a) => [a, a])], q.area);
  const area = areaS();
  const bind = (el, k, ev = "change") => { el.addEventListener(ev, () => { q[k] = el.type === "checkbox" ? el.checked : el.value; if (k === "city") { q.area = ""; area.replaceChildren(...areaS().children); } later(); }); return el; };
  const chips = h("div", { class: "chips", role: "group", "aria-label": "Work type" }, S.meta.skills.map((s) => {
    const c = h("button", { class: "chip", "aria-pressed": q.skill === s, onClick: () => { q.skill = s; chips.querySelectorAll(".chip").forEach((x) => x.setAttribute("aria-pressed", x === c)); later(); } }, SKILL_ICON[s] + " " + cap(s)); return c; }));
  const ver = h("input", { type: "checkbox", checked: q.verified });
  const view = h("div", { class: "stack" },
    h("h1", { style: "font-size:2rem" }, "Find help"), chips,
    h("div", { class: "card" }, h("div", { class: "fields" },
      field("City", bind(select(Object.keys(S.meta.areas), q.city), "city")), field("Area", bind(area, "area")),
      field("Shift", bind(select([["", "Any"], ...S.meta.shifts.map((s) => [s, cap(s)])], q.shift), "shift")),
      field("Your budget (₹/month)", bind(h("input", { type: "number", min: 0, step: 500, value: q.budget, placeholder: "e.g. 9000" }), "budget", "input")),
      field("Sort by", bind(select([["match", "Best match"], ["distance", "Nearest"], ["salary", "Lowest salary"], ["rating", "Top rated"]], q.sort), "sort"))),
      h("div", { class: "row sp", style: "margin-top:.75rem" }, h("label", { class: "row", style: "flex-direction:row" }, h("span", { class: "sw" }, bind(ver, "verified"), h("span")), "Only ID-verified"), hint)),
    count, results);
  run();
  const deep = Number(args[0]); if (deep) openWorker(deep).catch((e) => toast(e.message, true));
  const fav = h("button", { class: "btn ghost sm", onClick: async () => {
    const r = await get("/favorites"); modal("Saved workers", h("div", { class: "grid" }, r.workers.length ? r.workers.map((w) => workerPlate(w, { onOpen: (x) => openWorker(x.id) })) : [empty("No favourites yet", "Tap the heart on a worker to save them.")]), [], { drawer: true });
  } }, icon("heart"), "Saved");
  view.querySelector("h1").after(fav);
  return view;
}

export async function payments() {
  const d = await get("/payments");
  return h("div", { class: "stack" }, h("h1", { style: "font-size:2rem" }, "Payments"),
    h("div", { class: "grid g3" }, figure(money(d.held), "held safely (not yet paid out)"), figure(money(d.released), "paid to workers"), figure(d.items.length, "payments")),
    h("section", { class: "card" }, h("h2", null, "Ledger"),
      d.items.length ? h("div", { style: "overflow-x:auto" }, h("table", { class: "ledger" }, h("thead", null, h("tr", null, ["Date", "Worker", "Booking", "Amount", "Status"].map((t, i) => h("th", { class: i === 3 ? "r" : "" }, t)))),
        h("tbody", null, d.items.map((p) => h("tr", null, h("td", null, p.at), h("td", null, p.worker), h("td", null, h("a", { href: "#/bookings/" + p.booking }, "#" + p.booking)), h("td", { class: "r" }, money(p.amount)),
          h("td", null, h("span", { class: "badge " + (p.status === "held" ? "warn" : p.status === "released" ? "ok" : "bad") }, p.status))))))) : empty("No payments yet", "When you pay for a booking it shows up here.")),
    h("section", { class: "card" }, h("h2", null, "Where is my money?"),
      [["Is my payment safe?", "Yes. When you pay, the amount is held by HomeMatch (escrow). The worker only receives it after you confirm the work is done."],
       ["When does the worker get paid?", "Right after you tap “Confirm work done” on the booking. A 2% platform fee is deducted from the worker's side, never added to your bill."],
       ["What if the worker doesn't turn up?", "Open the booking and tap “Report an issue”. Support reviews it and can refund you in full, release the money, or split it."],
       ["Can I cancel after paying?", "Yes. If you cancel an active booking, held money is refunded to you."]]
        .map(([q, a]) => h("details", { class: "faq" }, h("summary", null, q), h("p", null, a)))));
}
