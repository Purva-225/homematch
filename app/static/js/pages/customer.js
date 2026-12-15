import { h, icon, field, select, modal, money, toast, cap, tilt, figure, empty, statusBadge, greeting, skeleton, SKILL_ICON, SKILL_TINT, SKILL_NAME, SKILL_SUB } from "../ui.js";
import { get, post } from "../api.js";
import { S } from "../state.js";
import { assistantPanel, workerRow, openWorker } from "./shared.js";
import { hireWizard } from "./hire.js";
import { PAY_LABEL, PAY_TONE, monthName } from "./bookings.js";

const SVGNS = "http://www.w3.org/2000/svg";
const sv = (tag, attrs = {}, ...kids) => { const e = document.createElementNS(SVGNS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); kids.forEach((c) => e.append(c)); return e; };
const saved = () => { try { return JSON.parse(sessionStorage.getItem("hm-find") || "{}"); } catch { return {}; } };
const store = (o) => { try { sessionStorage.setItem("hm-find", JSON.stringify(o)); } catch { /* ignore */ } };

export async function home({ user }) {
  const q0 = saved(), skill0 = q0.skill || "maid";
  const d = await get("/customer/dashboard");
  const sk = select(S.meta.skills.map((s) => [s, SKILL_NAME[s]]), skill0, { "aria-label": "Service" });
  const area = select([["", "Anywhere in " + user.city], ...S.meta.areas[user.city].map((a) => [a, a])], user.area, { "aria-label": "Area" });
  const go = (skill, extra = {}) => { store({ ...saved(), skill, city: user.city, area: area.value, ...extra }); location.hash = "#/find"; };
  const wiz = (skill) => hireWizard(skill, { onGo: (s) => go(skill, { hire: s.hire, hours: s.hours, shift: s.shift, needs: s.needs, minsal: s.min_salary, maxsal: s.max_salary || 30000, budget: "" }) });
  const rec = h("div", { class: "wlist" }, skeleton(1));
  get(`/workers?skill=${skill0}&city=${encodeURIComponent(user.city)}`).then((r) => rec.replaceChildren(...(r.workers.slice(0, 3).map((w) => workerRow(w, { onOpen: (x) => openWorker(x.id).catch((e) => toast(e.message, true)) })) || []),
    ...(r.workers.length ? [] : [h("div", { class: "card" }, empty("No workers yet", "Try another service or area."))]))).catch((e) => rec.replaceChildren(empty("Could not load suggestions", e.message)));
  return h("div", { class: "stack" },
    h("div", null, h("h1", { style: "font-size:2.1rem;margin:0" }, `${greeting()}, ${user.name.split(" ")[0]}`), h("p", { class: "muted" }, `📍 ${user.area}, ${user.city} · What do you need help with today?`)),
    h("form", { class: "searchbar", onSubmit: (e) => { e.preventDefault(); wiz(sk.value); } }, sk, area, h("button", { class: "btn", type: "submit" }, icon("search"), "Search")),
    h("section", { class: "cats", "aria-label": "Services" }, S.meta.skills.map((s) => tilt(h("button", { class: "cat", onClick: () => wiz(s) }, h("i", { style: `--c:${SKILL_TINT[s]}` }, SKILL_ICON[s]), SKILL_NAME[s], h("small", null, SKILL_SUB[s])), { max: 14, shift: 5 }))),
    h("div", { class: "grid g3" }, figure(d.active, "Active bookings", "cal", "green"), figure(d.pending, "Waiting for a reply", "clock", "amber"), figure(money(d.held), "Held safely for you", "lock", "violet")),
    h("div", { class: "grid g2" },
      h("section", { class: "stack" }, h("div", { class: "row sp" }, h("h2", null, h("span", { class: "pink" }, "AI Match"), " for you"), h("a", { href: "#/find", style: "color:var(--page-ink)" }, "View all")), rec),
      h("section", { class: "card" }, h("h2", null, "Needs your attention"),
        d.todo.length ? h("div", { class: "stack" }, d.todo.map((b) => h("a", { href: "#/bookings/" + b.id, class: "row sp", style: "text-decoration:none;color:inherit" },
          h("span", null, h("b", null, b.other.name), " · ", cap(b.skill)), statusBadge(b.status))))
          : h("div", { class: "empty" }, h("b", null, "All caught up"), "Nothing needs you right now.", h("div", { style: "margin-top:1rem" }, h("a", { class: "btn", href: "#/find" }, "Find a worker"))))),
    assistantPanel(["What salary should I pay a cook?", "Is my payment safe?", "What if two families want the same worker?"]));
}

function mapView(list, center, radius, open) {
  const W = 640, H = 300, cx = W / 2, cy = H / 2, R = 118, scale = R / Math.max(radius, 1);
  const s = sv("svg", { class: "map", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Map of ${list.length} workers within ${radius} km` });
  const bg = sv("g");
  bg.innerHTML = `<rect width="${W}" height="${H}" fill="#f3ebe2"/><path d="M0 238C110 200 190 270 320 232S520 190 640 224V300H0z" fill="#cfe0f5"/>
    <ellipse cx="120" cy="70" rx="70" ry="34" fill="#d5ecd9"/><ellipse cx="540" cy="86" rx="58" ry="30" fill="#d5ecd9"/>
    <g stroke="#fff" stroke-width="8" stroke-linecap="round" fill="none"><path d="M0 120H640"/><path d="M0 200L640 70"/><path d="M200 0V300"/><path d="M440 0L380 300"/></g>
    <g stroke="#f7f9ff" stroke-width="3" fill="none"><path d="M0 60H640M0 270H640M90 0V300M320 0V300M560 0V300"/></g>`;
  s.append(bg);
  s.append(sv("circle", { cx, cy, r: R, fill: "rgba(11,92,171,.09)", stroke: "#8b5a36", "stroke-width": 2, "stroke-dasharray": "6 5" }));
  const lbl = sv("text", { x: cx + R - 4, y: cy - 6, "text-anchor": "end", "font-size": 12, "font-weight": 600, fill: "#8b5a36", "font-family": "Poppins,sans-serif" }); lbl.textContent = radius + " km";
  s.append(lbl);
  const kx = 111.32 * Math.cos((center.lat * Math.PI) / 180);
  list.forEach((w) => {
    if (w.lat == null) return;
    const x = cx + (w.lng - center.lng) * kx * scale, y = cy - (w.lat - center.lat) * 110.57 * scale;
    if (x < 14 || x > W - 14 || y < 30 || y > H - 6) return;
    const g = sv("g", { class: "pin", transform: `translate(${x.toFixed(1)} ${y.toFixed(1)})`, tabindex: 0, role: "button", "aria-label": `${w.name}, ${w.distance_km} km away` });
    g.append(sv("path", { d: "M0 0c-8-11-13-16-13-23a13 13 0 0 1 26 0c0 7-5 12-13 23z", fill: "#8b5a36", stroke: "#fff", "stroke-width": 2 }), sv("circle", { cy: -23, r: 5, fill: "#fff" }));
    const t = sv("title"); t.textContent = `${w.name} · ${w.distance_km} km · ${money(w.expected_salary)}`; g.append(t);
    g.addEventListener("click", () => open(w)); g.addEventListener("keydown", (e) => { if (e.key === "Enter") open(w); });
    s.append(g);
  });
  const me = sv("g"); me.innerHTML = `<circle cx="${cx}" cy="${cy}" r="16" fill="#8b5a36" opacity=".22"/><circle cx="${cx}" cy="${cy}" r="8" fill="#8b5a36" stroke="#fff" stroke-width="3"/>`;
  s.append(me);
  return s;
}

export async function find({ args, user }) {
  const q = { skill: "maid", city: user.city, area: "", shift: "", budget: "", verified: false, sort: "match", dist: 20, exp: 0, minsal: 0, maxsal: 30000, hire: "", hours: 0, needs: [], view: "map", ...saved() };
  let all = [], center = { lat: 0, lng: 0 }, hiddenN = 0, groups = {};
  const REASONS = [["quality", "The quality of work was not good"], ["punctuality", "Often late or absent"], ["behaviour", "Behaviour or attitude"], ["trust", "A trust or safety concern"],
    ["price", "It was too expensive for me"], ["fit", "Their skills did not fit what I need"], ["no_longer_needed", "I no longer need help"], ["other", "Something else"]];
  let why = ""; const whyBox = h("div");
  const drawWhy = () => whyBox.replaceChildren(...(why ? [h("div", { class: "card flat row sp" }, h("span", null, "Suggestions are tuned for: ", h("b", null, REASONS.find((r) => r[0] === why)?.[1] || "")),
    h("button", { class: "btn ghost sm", onClick: () => { why = ""; drawWhy(); load(); } }, "Clear"))] : []));
  const asked = (skill) => { try { return sessionStorage.getItem("hm.rehire." + skill) === "1"; } catch { return false; } };
  const markAsked = (skill) => { try { sessionStorage.setItem("hm.rehire." + skill, "1"); } catch { /* ignore */ } };
  // Before suggesting anyone, find out whether this customer has hired for this job before and how it went.
  const askRehire = async () => {
    const skill = q.skill; if (asked(skill)) return; markAsked(skill);
    let ctx; try { ctx = await get("/rehire?skill=" + skill); } catch { return; }
    if (!ctx.has_previous) return;
    const last = ctx.previous.find((p) => p.laid_off) || ctx.previous[0];
    const step2 = () => {
      const sel = select([["", "Choose a reason"], ...REASONS], last.ended_reason || "");
      modal("Why did you let them go?", h("div", { class: "stack" }, h("p", { class: "muted" }, "We will suggest workers who are strong where it mattered to you, and we will not suggest " + last.worker + " again."), field("The main reason", sel)),
        [{ label: "Show suggestions", run: async () => {
          if (!sel.value) throw new Error("Please choose a reason.");
          why = sel.value; if (last.laid_off) await post("/rehire/reason", { booking_id: last.booking_id, reason: why }).catch(() => {});
          drawWhy(); load();
        } }]);
    };
    modal("Quick question", h("div", { class: "stack" }, h("p", null, `Did you book a worker earlier for the same job you are searching for (${SKILL_NAME[skill].toLowerCase()})?`)),
      [{ label: "No", cls: "ghost" }, { label: "Yes, I did", run: async () => { setTimeout(step2, 50); } }]);
  };
  const pick = h("div"), results = h("div", { class: "wlist", "aria-live": "polite" }), count = h("p", { class: "muted", style: "margin:0" });
  const mapBox = h("div", { class: "card mapcard" }), hint = h("small", { class: "muted" });
  const open = (w) => openWorker(w.id, { offer: Number(q.budget) || null, shift: q.shift, from: center }).catch((e) => toast(e.message, true));

  const paint = () => {
    store(q);
    const rows = all.filter((w) => (w.distance_km ?? 0) <= q.dist && w.experience >= q.exp && w.expected_salary <= q.maxsal);
    count.textContent = `Showing ${rows.length} of ${all.length} ${SKILL_NAME[q.skill].toLowerCase()}${all.length === 1 ? "" : "s"} near ${q.area || q.city}`;
    let lastG = -1;
    const cards = rows.flatMap((w) => { const head = q.sort === "match" && w.group !== lastG && (lastG = w.group, true) ? [h("h3", { class: "grouphead" }, groups[w.group] || "")] : []; return [...head, workerRow(w, { offer: Number(q.budget) || null, onOpen: open, from: center })]; });
    results.replaceChildren(...(rows.length ? cards : [h("div", { class: "card" }, empty("No match", "Try a wider distance, a higher salary limit or another area."))]),
      ...(hiddenN ? [h("p", { class: "muted" }, `${hiddenN} worker${hiddenN === 1 ? " is" : "s are"} not shown because they avoid some of the work you listed.`)] : []));
    pick.replaceChildren(...(q.hire ? [h("div", { class: "card flat row sp" }, h("span", null, "Looking for: ", h("b", null, `${{ full: "Full time", half: "Half day", ondemand: "On demand" }[q.hire]}${q.hours ? ", " + q.hours + " hrs/day" : ""}`),
      q.needs.length ? ` · work includes ${q.needs.map((k) => S.meta.needs[k].toLowerCase()).join(", ")}` : "", q.minsal || q.maxsal < 30000 ? ` · ${q.minsal ? money(q.minsal) : "any"} to ${q.maxsal < 30000 ? money(q.maxsal) : "any"}` : ""),
      h("button", { class: "btn ghost sm", onClick: () => hireWizard(q.skill, { onGo: (s) => { Object.assign(q, { hire: s.hire, hours: s.hours, shift: s.shift || q.shift, needs: s.needs, minsal: s.min_salary, maxsal: s.max_salary || 30000 }); maxS.value = q.maxsal; lab(); load(); } }) }, "Change"))] : []));
    mapBox.hidden = q.view !== "map";
    if (q.view === "map") mapBox.replaceChildren(mapView(rows, center, q.dist, open));
  };
  let timer, ctl = 0;
  const load = async () => {
    const my = ++ctl; store(q);
    results.replaceChildren(skeleton(2));
    get(`/estimate?skill=${q.skill}&city=${encodeURIComponent(q.city)}&experience=4&rating=4.2`).then((r) => { hint.textContent = `Typical ${q.skill} salary in ${q.city}: about ${money(r.salary)}`; }).catch(() => {});
    const p = new URLSearchParams({ skill: q.skill, city: q.city, sort: q.sort, ...(q.area ? { area: q.area } : {}), ...(q.shift ? { shift: q.shift } : {}), ...(q.budget ? { budget: q.budget } : {}), ...(q.verified ? { verified: 1 } : {}), ...(why ? { reason: why } : {}),
      ...(q.hire ? { hire: q.hire } : {}), ...(q.needs?.length ? { needs: q.needs.join(",") } : {}), ...(q.minsal ? { min_salary: q.minsal } : {}), ...(q.maxsal < 30000 ? { max_salary: q.maxsal } : {}) });
    try { const r = await get("/workers?" + p); if (my !== ctl) return; all = r.workers; center = r.center; hiddenN = r.hidden_by_limits || 0; groups = r.groups || {}; paint(); }
    catch (e) { results.replaceChildren(h("div", { class: "card" }, empty("Search failed", e.message))); }
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(load, 250); };

  // ---- filter controls
  const chipsFor = (opts, key, onChange) => { const box = h("div", { class: "radio", role: "group" });
    const draw = () => box.replaceChildren(...opts.map(([v, l]) => h("button", { type: "button", class: "chip", "aria-pressed": String(q[key]) === String(v), onClick: () => { q[key] = typeof v === "number" ? v : v; draw(); onChange(); } }, l)));
    draw(); return box; };
  const areaSel = () => select([["", "Anywhere in " + q.city], ...S.meta.areas[q.city].map((a) => [a, a])], q.area);
  let area = areaSel();
  const city = select(Object.keys(S.meta.areas), q.city);
  city.addEventListener("change", () => { q.city = city.value; q.area = ""; const n = areaSel(); area.replaceChildren(...n.children); area.value = ""; load(); });
  area.addEventListener("change", () => { q.area = area.value; load(); });
  const distL = h("span"), salL = h("span");
  const dist = h("input", { type: "range", min: 1, max: 30, value: q.dist, "aria-label": "Maximum distance in km" });
  const sal = h("input", { type: "range", min: 3000, max: 30000, step: 500, value: q.maxsal, "aria-label": "Maximum monthly salary" }), maxS = sal;
  const lab = () => { distL.textContent = `Within ${q.dist} km`; salL.textContent = q.maxsal >= 30000 ? "No limit" : `Up to ${money(q.maxsal)}`; };
  lab();
  dist.addEventListener("input", () => { q.dist = Number(dist.value); lab(); paint(); });
  sal.addEventListener("input", () => { q.maxsal = Number(sal.value); lab(); later(); });
  const minI = h("input", { type: "number", min: 0, step: 500, value: q.minsal || "", placeholder: "Lowest salary", "aria-label": "Lowest monthly salary" });
  minI.addEventListener("input", () => { q.minsal = Number(minI.value) || 0; later(); });
  const budget = h("input", { type: "number", min: 0, step: 500, value: q.budget, placeholder: "e.g. 9000", "aria-label": "Your budget per month" });
  budget.addEventListener("input", () => { q.budget = budget.value; later(); });
  const shift = select([["", "Any shift"], ...S.meta.shifts.map((s) => [s, cap(s)])], q.shift);
  shift.addEventListener("change", () => { q.shift = shift.value; load(); });
  const ver = h("input", { type: "checkbox", checked: q.verified, "aria-label": "Only ID verified" });
  ver.addEventListener("change", () => { q.verified = ver.checked; load(); });
  const sort = select([["match", "Best match"], ["distance", "Nearest"], ["salary", "Lowest salary"], ["rating", "Top rated"]], q.sort, { "aria-label": "Sort by" });
  sort.addEventListener("change", () => { q.sort = sort.value; load(); });
  const skills = chipsFor(S.meta.skills.map((s) => [s, SKILL_ICON[s] + " " + SKILL_NAME[s]]), "skill", () => { why = ""; drawWhy(); load(); askRehire(); });
  const exps = chipsFor([[0, "Any"], [1, "1+ yrs"], [3, "3+ yrs"], [5, "5+ yrs"], [10, "10+ yrs"]], "exp", paint);
  const view = h("div", { class: "seg", role: "group", "aria-label": "View" });
  const drawView = () => view.replaceChildren(h("button", { "aria-pressed": q.view === "map", onClick: () => { q.view = "map"; drawView(); paint(); } }, icon("map"), " Map"), h("button", { "aria-pressed": q.view === "list", onClick: () => { q.view = "list"; drawView(); paint(); } }, icon("list"), " List"));
  drawView();
  view.querySelectorAll("svg").forEach((s) => { s.style.cssText = "width:14px;height:14px;vertical-align:-2px"; });
  const reset = () => { Object.assign(q, { skill: "maid", area: "", shift: "", budget: "", verified: false, sort: "match", dist: 20, exp: 0, minsal: 0, maxsal: 30000, hire: "", hours: 0, needs: [] }); location.hash = "#/find"; store(q); window.dispatchEvent(new Event("hashchange")); };

  const filters = h("aside", { class: "card filters", "aria-label": "Filters" },
    h("h3", null, "Filters", h("button", { class: "btn ghost sm", onClick: reset }, "Reset")),
    h("div", { class: "grp" }, h("span", { class: "lbl" }, "Work type"), skills),
    h("div", { class: "grp" }, h("span", { class: "lbl" }, "Location"), city, area),
    h("div", { class: "grp" }, h("span", { class: "lbl" }, "Distance", distL), dist),
    h("div", { class: "grp" }, h("span", { class: "lbl" }, "Experience"), exps),
    h("div", { class: "grp" }, h("span", { class: "lbl" }, "Price range", salL), field("From (₹ / month)", minI), sal, field("Your budget per month (for match and chance of yes)", budget), hint),
    h("div", { class: "grp" }, h("span", { class: "lbl" }, "Availability"), shift, h("label", { class: "toggle" }, h("span", { class: "sw" }, ver, h("span")), "Only ID-verified workers")));

  const view$ = h("div", { class: "stack" },
    h("div", { class: "row sp" }, h("h1", { class: "page-title" }, "Find Workers"),
      h("button", { class: "btn ghost sm", onClick: async () => { const r = await get("/favorites"); modal("Saved workers", h("div", { class: "wlist" }, r.workers.length ? r.workers.map((w) => workerRow(w, { onOpen: (x) => openWorker(x.id) })) : [empty("No saved workers yet", "Tap the heart on a worker to save them.")]), [], { wide: true }); } }, icon("heart"), "Saved")),
    h("div", { class: "find" }, filters,
      h("section", { class: "stack" }, whyBox, pick, h("div", { class: "row sp" }, count, h("div", { class: "row", style: "gap:.6rem" }, view, h("div", { style: "min-width:150px" }, sort))), mapBox, results)));
  load(); askRehire();
  const deep = Number(args[0]); if (deep) open({ id: deep });
  return view$;
}

function payResult(id) {
  const box = h("section", { class: "card payres stack" }, h("p", { class: "muted" }, "Checking your payment…"));
  let tries = 0;
  const draw = (r) => {
    const ok = r.status === "held" || r.status === "released", bad = r.status === "failed", wait = r.status === "created";
    box.replaceChildren(h("div", { class: "pr-ico " + (ok ? "ok" : bad ? "bad" : "wait") }, ok ? "✓" : bad ? "✕" : "…"),
      h("h2", { style: "margin:0" }, ok ? "Payment successful" : bad ? "Payment failed" : wait ? "We could not confirm your payment yet" : "Payment " + r.status),
      h("p", { class: "muted", style: "margin:0;max-width:34ch" }, ok ? `${money(r.amount)} for ${r.period ? monthName(r.period) : "this month"} is held safely. ${r.worker} is confirmed. You release it when the work is done.`
        : bad ? (r.failure || "The bank did not accept the payment.") + " You were not charged. You can try again."
        : wait ? "If money was deducted, it will be confirmed here shortly or returned to you. You can also check Bookings." : ""),
      h("div", { class: "row", style: "justify-content:center" }, h("a", { class: "btn gold", href: "#/bookings/" + id }, ok ? "View booking" : "Try again"), h("a", { class: "btn ghost", href: "#/payments" }, "All payments")));
  };
  const poll = async () => {
    try { const r = await get("/payments/status/" + id); if (r.status === "created" && ++tries < 6) { setTimeout(poll, 2000); return; } draw(r); }
    catch (e) { box.replaceChildren(h("p", { class: "badge bad" }, e.message)); }
  };
  poll();
  return box;
}

export async function payments({ args } = {}) {
  if (args && args[0] === "result" && args[1]) return h("div", { class: "stack" }, h("h1", { class: "page-title" }, "Payment"), payResult(args[1]));
  const d = await get("/payments");
  return h("div", { class: "stack" }, h("h1", { class: "page-title" }, "Payments"),
    h("div", { class: "grid g3" }, figure(money(d.held), "Held safely, not yet paid out", "lock", "violet"), figure(money(d.released), "Paid to workers", "check", "green"), figure(d.items.length, "Payments", "wallet", "pink")),
    h("section", { class: "card" }, h("h2", null, "Ledger"),
      d.items.length ? h("div", { style: "overflow-x:auto" }, h("table", { class: "ledger" }, h("thead", null, h("tr", null, ["Date", "Worker", "Booking", "Amount", "Status"].map((t, i) => h("th", { class: i === 3 ? "r" : "" }, t)))),
        h("tbody", null, d.items.map((p) => h("tr", null, h("td", null, p.at), h("td", null, p.worker), h("td", null, h("a", { href: "#/bookings/" + p.booking }, "#" + p.booking)), h("td", { class: "r" }, money(p.amount)),
          h("td", null, h("span", { class: "badge " + PAY_TONE[p.status] }, PAY_LABEL[p.status] || p.status))))))) : empty("No payments yet", "When you pay for a booking it shows up here.")),
    h("section", { class: "card" }, h("h2", null, "Where is my money?"),
      [["Is my payment safe?", "Yes. When you pay, the amount is held by HomeMatch (escrow). The worker only receives it after you confirm the work is done."],
       ["When does the worker get paid?", "Right after you tap “Confirm work done” on the booking. A 2% platform fee is deducted from the worker's side, never added to your bill."],
       ["What if the worker does not turn up?", "Open the booking and tap “Report an issue”. Support reviews it and can refund you in full, release the money, or split it."],
       ["Can I cancel after paying?", "Yes. If you cancel an active booking, held money is refunded to you."]]
        .map(([q, a]) => h("details", { class: "faq" }, h("summary", null, q), h("p", { class: "muted" }, a)))));
}
