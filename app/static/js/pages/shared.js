import { h, icon, field, select, modal, money, toast, cap, stars, avatar, SKILL_ICON, SKILL_NAME, bar } from "../ui.js";
import { get, post, del } from "../api.js";
import { S } from "../state.js";
import { viewResume } from "./mydetails.js";
const JOB = { full: "Full-time", part: "Part-time", livein: "Live-in" };

export function assistantPanel(examples) {
  const log = h("div", { class: "stack", "aria-live": "polite" });
  const inp = h("input", { placeholder: "Ask a question…", "aria-label": "Ask the assistant" });
  const ask = async (q) => {
    if (!q.trim()) return;
    log.append(h("p", { class: "badge info" }, q));
    inp.value = "";
    const wait = h("p", { class: "muted" }, "Thinking…"); log.append(wait);
    try { const r = await post("/assistant", { message: q }); wait.replaceWith(h("p", null, r.reply)); } catch (e) { wait.replaceWith(h("p", { class: "badge bad" }, e.message)); }
  };
  return h("section", { class: "card stack" }, h("h3", null, h("span", { class: "pink" }, "Ask HomeMatch AI")),
    h("div", { class: "chips" }, examples.map((e) => h("button", { class: "chip", onClick: () => ask(e) }, e))), log,
    h("form", { class: "row", onSubmit: (e) => { e.preventDefault(); ask(inp.value); } }, h("div", { class: "grow" }, inp), h("button", { class: "btn sm", type: "submit" }, "Ask")));
}

export const starsStr = (n) => "★".repeat(Math.round(n)) + "☆".repeat(5 - Math.round(n));
const verifiedBadge = (w) => (w.verified === "verified" ? h("span", { class: "badge ok" }, "✔ Verified") : null);

function heartBtn(w, onFav) {
  const b = h("button", { class: "heart", "aria-pressed": !!w.fav, "aria-label": w.fav ? "Remove from saved" : "Save worker", onClick: async (e) => {
    e.stopPropagation();
    try { w.fav ? await del("/favorites/" + w.id) : await post("/favorites/" + w.id); w.fav = !w.fav; b.setAttribute("aria-pressed", w.fav); onFav?.(w); } catch (x) { toast(x.message, true); }
  } }, icon("heart"));
  return b;
}

// Opens Google Maps with driving directions to the worker's area (from the search point when we know it, else from the person's own location).
export function mapsUrl(w, from) {
  if (w.lat == null || w.lng == null) return null;
  const o = from && from.lat ? `&origin=${from.lat},${from.lng}` : "";
  return `https://www.google.com/maps/dir/?api=1${o}&destination=${w.lat},${w.lng}&travelmode=driving`;
}
const mapLink = (w, from, cls = "btn sm ghost") => { const u = mapsUrl(w, from);
  return u && S.user.role === "customer" ? h("a", { class: cls, href: u, target: "_blank", rel: "noopener noreferrer", title: "Open directions in Google Maps", "aria-label": `Directions to ${w.name} in Google Maps`, onClick: (e) => e.stopPropagation() }, icon("map"), "Map") : null; };

export function workerRow(w, { offer, onOpen, onFav, from } = {}) {
  const customer = S.user.role === "customer";
  return h("article", { class: "wrow", tabindex: 0, role: "button", "aria-label": `${w.name}, ${w.skill}. View profile`, onClick: () => onOpen?.(w), onKeydown: (e) => { if (e.key === "Enter") onOpen?.(w); } },
    avatar(w.name, w.id, "lg"),
    h("div", { style: "min-width:0" },
      h("div", { class: "row", style: "gap:.5rem" }, h("h3", null, w.name), verifiedBadge(w), w.match != null ? h("span", { class: "badge pink", title: "How well this worker fits your search" }, w.match + "% match") : null,
        w.same_society ? h("span", { class: "badge ok" }, "In your apartment") : null),
      h("div", { class: "sub" }, `${SKILL_ICON[w.skill]} ${SKILL_NAME[w.skill]} · ${w.experience} yrs experience · ${w.area}, ${w.city}`),
      h("div", { class: "meta" }, h("span", { class: "badge" }, w.rating ? `★ ${w.rating.toFixed(1)}` : "New"), w.jobs_done ? h("span", { class: "badge" }, `${w.jobs_done} jobs`) : null,
        w.distance_km != null ? h("span", { class: "badge" }, `${w.distance_km} km away`) : null, w.eta_min ? h("span", { class: "badge" }, `~${w.eta_min} min to reach you`) : null, h("span", { class: "badge" }, cap(w.shift)), h("span", { class: "badge" }, JOB[w.job_type] || "Full-time"),
        w.queue ? h("span", { class: "badge warn" }, `${w.queue} waiting`) : h("span", { class: "badge ok" }, "No queue")),
      w.why?.length ? h("div", { class: "whyline" }, "✓ " + w.why.join(" · ")) : null,
      customer && w.willing === false ? h("div", { class: "muted", style: "font-size:.8rem" }, `Usually works within ${w.max_km} km${w.work_areas?.length ? " in " + w.work_areas.join(", ") : ""}`) : null),
    h("div", { class: "wside" },
      h("div", { class: "price" }, money(w.expected_salary), h("small", null, " / month")),
      w.accept_prob != null ? h("div", { class: "chance" }, `Chance of yes at ${money(offer)}: ${Math.round(w.accept_prob * 100)}%`, bar(w.accept_prob * 100, w.accept_prob < .35 ? "clay" : w.accept_prob < .6 ? "gold" : "")) : null,
      h("div", { class: "row", style: "gap:.3rem" }, customer ? heartBtn(w, onFav) : null, mapLink(w, from), h("span", { class: "btn sm" }, "View Profile"))));
}

export async function openWorker(id, { offer, shift, onDone, from } = {}) {
  const r = await get("/workers/" + id), w = r.worker;
  let tab = "about";
  const panel = h("div"), tabs = h("div", { class: "tabs", role: "tablist" });
  const fact = (k, v) => h("div", { class: "row sp", style: "border-bottom:1px solid var(--line);padding:.5rem 0" }, h("span", { class: "muted" }, k), h("b", null, v));
  const draw = () => {
    tabs.replaceChildren(...[["about", "About"], ["experience", "Experience"], ["availability", "Availability"], ["reviews", "Reviews"]].map(([k, l]) =>
      h("button", { role: "tab", "aria-selected": k === tab, onClick: () => { tab = k; draw(); } }, l)));
    if (tab === "about") panel.replaceChildren(h("div", { class: "stack" }, h("p", null, w.bio || "No bio yet."),
      h("div", null, h("small", { class: "muted" }, "Skills and details"), h("div", { class: "chips", style: "margin-top:.4rem" }, [SKILL_NAME[w.skill], `${cap(w.shift)} shift`, ...w.languages.split(",").map((x) => x.trim())].map((x) => h("span", { class: "tag" }, x)))),
      fact("Lives in", `${w.society ? w.society + ", " : ""}${w.area}, ${w.city}`), fact("Job type", JOB[w.job_type] || "Full-time"), w.age ? fact("Age", w.age + " years") : null,
      fact("Willing to work", `${w.work_areas?.length ? w.work_areas.join(", ") : "Anywhere in " + w.city} · within ${w.max_km} km`), fact("Languages", w.languages),
      w.skills_extra?.length ? h("div", { class: "chips" }, w.skills_extra.map((x) => h("span", { class: "tag" }, x))) : null,
      w.limits?.length ? h("div", { class: "card flat" }, h("b", null, "Work limits"), h("div", { class: "chips", style: "margin-top:.4rem" }, w.limits.map((k) => h("span", { class: "tag" }, S.meta.limits[k])))) : null));
    if (tab === "experience") panel.replaceChildren(h("div", null, fact("Experience", `${w.experience} years`), fact("Jobs completed on HomeMatch", w.jobs_done), fact("Member since", r.member_since),
      fact("ID verification", w.verified === "verified" ? "Verified" : "Not verified"), fact("HomeMatch ID", w.hm_id), h("div", { style: "margin-top:.8rem" }, h("small", { class: "muted" }, `Trust score ${w.trust}/100`), bar(w.trust, "pinkbar"))));
    if (tab === "availability") panel.replaceChildren(h("div", null, fact("Status", w.available ? "Taking new work" : "Not taking new work"), fact("Shift", cap(w.shift)), fact("Requests waiting", w.queue),
      h("p", { class: "muted", style: "margin-top:.8rem" }, w.queue >= 3 ? "Several families have asked already. Requests are answered in order and the worker picks one." : "Few requests are waiting, so you may get a quick reply.")));
    if (tab === "reviews") panel.replaceChildren(r.reviews.length ? h("div", { class: "stack" }, r.reviews.map((v) => h("div", null, h("b", { style: "color:#f5a524" }, "★".repeat(v.stars)), " ", h("b", null, v.by), h("small", { class: "muted" }, " · " + v.at), h("br"), v.text || "No comment."))) : h("p", { class: "muted" }, "No reviews yet."));
  };
  draw();
  const total = r.review_count || 0;
  const summary = h("div", { class: "card flat stack" }, h("h3", null, "Ratings and reviews"),
    h("div", { class: "row" }, h("div", { class: "rbig" }, w.rating ? w.rating.toFixed(1) : "–"), h("div", null, h("div", { style: "color:#f5a524;font-size:1.1rem" }, starsStr(w.rating || 0)), h("small", { class: "muted" }, `${total} review${total === 1 ? "" : "s"}`))),
    [5, 4, 3, 2, 1].map((n) => h("div", { class: "rbar" }, h("span", null, n), bar(total ? (r.breakdown[n] / total) * 100 : 0, "gold"), h("small", { class: "muted" }, total ? Math.round((r.breakdown[n] / total) * 100) + "%" : "0%"))));

  const body = h("div", { class: "stack" },
    h("div", { class: "prof" }, avatar(w.name, w.id, "xl"),
      h("div", { class: "stack" },
        h("div", { class: "row", style: "gap:.6rem" }, h("h2", { style: "margin:0;font-size:1.7rem" }, w.name), verifiedBadge(w)),
        h("div", null, h("b", { style: "color:#f5a524" }, starsStr(w.rating || 0)), " ", h("b", null, w.rating ? w.rating.toFixed(1) : "New"), h("span", { class: "muted" }, ` (${total} reviews)`)),
        h("div", { class: "muted" }, `${SKILL_ICON[w.skill]} ${SKILL_NAME[w.skill]} · ${w.experience} years experience`),
        h("div", { class: "muted" }, `📍 ${w.area}, ${w.city}${w.distance_km != null ? " · " + w.distance_km + " km away" : ""}`),
        h("div", { class: "row" }, h("div", { class: "figure" }, money(w.expected_salary), h("small", { class: "muted" }, "per month · fair price " + money(r.fair_salary)))),
        h("div", { class: "row" }, h("button", { class: "btn", onClick: () => hire(w, r, { offer, shift, onDone }) }, icon("send"), "Send Hiring Request"), mapLink(w, from), S.user.role === "customer" ? heartBtn(w) : null,
          h("button", { class: "btn sm ghost", onClick: () => viewResume(w.id).catch((e) => toast(e.message, true)) }, "Resume")))),
    h("div", { class: "pcols" }, h("div", { class: "card flat" }, tabs, panel), summary));
  modal("Worker profile", body, [], { wide: true });
}

function hire(w, r, { offer, shift, onDone }) {
  const today = new Date().toISOString().slice(0, 10);
  const sh = select(w.shift === "fullday" ? S.meta.shifts : [w.shift], shift && (w.shift === "fullday" || shift === w.shift) ? shift : (w.shift === "fullday" ? "morning" : w.shift));
  const sal = h("input", { type: "number", min: 1000, step: 100, value: offer || w.expected_salary, "aria-label": "Monthly salary offer" });
  const start = h("input", { type: "date", min: today, value: today });
  const note = h("textarea", { placeholder: "Anything the worker should know? (flat size, timings, pets)", maxlength: 300 });
  const hint = h("small", { class: "muted" });
  let st = {}; try { st = JSON.parse(sessionStorage.getItem("hm-find") || "{}"); } catch { /* ignore */ }
  const htype = select(Object.entries(S.meta.hire_types), st.hire || "full", { "aria-label": "Hire type" });
  const hrs = select([[0, "Not sure"], ...S.meta.hire_hours.map((n) => [n, n + " hours / day"])], st.hours || 0, { "aria-label": "Hours per day" });
  const upd = () => { const p = Number(sal.value) / w.expected_salary; hint.textContent = `Expected ${money(w.expected_salary)} · fair estimate ${money(r.fair_salary)} · you offer ${Math.round(p * 100)}% of expected`; };
  sal.addEventListener("input", upd); upd();
  const demand = h("div");
  if (S.user.role === "customer") get(`/pricing/quote?skill=${w.skill}&city=${encodeURIComponent(w.city)}&area=${encodeURIComponent(w.area)}`).then((q) => {
    if (q.level === "normal") return;
    demand.replaceChildren(h("div", { class: "card flat demand " + q.level }, h("span", null, q.message + ` A good offer now is about ${money(q.suggested)}.`),
      h("button", { type: "button", class: "btn sm ghost", onClick: () => { sal.value = q.suggested; upd(); } }, "Use " + money(q.suggested))));
  }).catch(() => {});
  const body = h("div", { class: "stack" }, demand, w.queue >= 3 ? h("p", { class: "badge warn" }, `${w.queue} families already asked. Requests are answered in order.`) : null,
    h("div", { class: "fields" }, field("Shift", sh), field("Start date", start), field("Offer (₹ per month)", sal)), h("div", { class: "fields" }, field("Hire type", htype), field("Hours per day", hrs)), hint, field("Note", note));
  modal(`Request ${w.name.split(" ")[0]}`, body, [{ label: "Send request", run: async () => {
    const res = await post("/bookings", { worker_id: w.id, shift: sh.value, salary: Number(sal.value), start_date: start.value, note: note.value, hire_type: htype.value, hours: Number(hrs.value), needs: st.needs || [] });
    toast(res.your_position > 1 ? `Request sent. You are #${res.your_position} in the queue.` : "Request sent! You are first in line.");
    document.querySelectorAll("dialog").forEach((d) => { d.close(); d.remove(); });
    onDone?.(res.booking); location.hash = "#/bookings/" + res.booking.id;
  } }]);
}
