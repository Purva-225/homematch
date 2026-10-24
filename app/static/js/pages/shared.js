import { h, icon, field, select, modal, money, toast, cap, initials, stars, SKILL_ICON, bar, empty } from "../ui.js";
import { get, post, del } from "../api.js";
import { S } from "../state.js";

export function assistantPanel(examples) {
  const log = h("div", { class: "stack", "aria-live": "polite" });
  const inp = h("input", { placeholder: "Ask in Hindi or English…", "aria-label": "Ask the assistant" });
  const ask = async (q) => {
    if (!q.trim()) return;
    log.append(h("p", { class: "badge info" }, q));
    inp.value = "";
    const wait = h("p", { class: "muted" }, "Thinking…"); log.append(wait);
    try { const r = await post("/assistant", { message: q }); wait.replaceWith(h("p", null, r.reply)); } catch (e) { wait.replaceWith(h("p", { class: "badge bad" }, e.message)); }
  };
  return h("section", { class: "card" }, h("h3", null, "Ask HomeMatch"),
    h("div", { class: "chips" }, examples.map((e) => h("button", { class: "chip", onClick: () => ask(e) }, e))), log,
    h("form", { class: "row", style: "margin-top:.75rem", onSubmit: (e) => { e.preventDefault(); ask(inp.value); } }, h("div", { class: "grow" }, inp), h("button", { class: "btn sm gold", type: "submit" }, "Ask")));
}

export function workerPlate(w, { offer, onOpen, onFav } = {}) {
  const heart = h("button", { class: "heart", "aria-pressed": !!w.fav, "aria-label": w.fav ? "Remove from favourites" : "Save to favourites", onClick: async (e) => {
    e.stopPropagation();
    try { w.fav ? await del("/favorites/" + w.id) : await post("/favorites/" + w.id); w.fav = !w.fav; heart.setAttribute("aria-pressed", w.fav); onFav?.(w); } catch (x) { toast(x.message, true); }
  } }, icon("heart"));
  return h("article", { class: "plate", tabindex: 0, role: "button", "aria-label": `${w.name}, ${w.skill}`, onClick: () => onOpen?.(w), onKeydown: (e) => { if (e.key === "Enter") onOpen?.(w); } },
    w.match != null ? h("span", { class: "match", title: "How well this worker fits your search" }, w.match + "% match") : null,
    h("div", { class: "skill" }, SKILL_ICON[w.skill], " ", w.skill),
    h("h3", null, w.name),
    h("div", { class: "row sp" }, h("div", { class: "price" }, money(w.expected_salary), h("small", null, " /month")), S.user.role === "customer" ? heart : null),
    h("div", { class: "meta" },
      h("span", { class: "badge" }, stars(w.rating)), h("span", { class: "badge" }, `${w.experience} yrs`),
      w.distance_km != null ? h("span", { class: "badge" }, `${w.distance_km} km`) : null, h("span", { class: "badge" }, cap(w.shift)),
      w.verified === "verified" ? h("span", { class: "badge ok" }, "✔ Verified") : null,
      w.queue ? h("span", { class: "badge warn" }, `${w.queue} waiting`) : h("span", { class: "badge ok" }, "No queue")),
    w.accept_prob != null ? h("div", null, h("small", { class: "muted" }, `Chance of yes at ${money(offer)}: ${Math.round(w.accept_prob * 100)}%`), bar(w.accept_prob * 100, w.accept_prob < .35 ? "clay" : w.accept_prob < .6 ? "gold" : "")) : null);
}

export async function openWorker(id, { offer, shift, onDone } = {}) {
  const r = await get("/workers/" + id), w = r.worker;
  const today = new Date().toISOString().slice(0, 10);
  const sh = select(w.shift === "fullday" ? S.meta.shifts : [w.shift], shift && (w.shift === "fullday" || shift === w.shift) ? shift : (w.shift === "fullday" ? "morning" : w.shift));
  const sal = h("input", { type: "number", min: 1000, step: 100, value: offer || w.expected_salary, "aria-label": "Monthly salary offer" });
  const start = h("input", { type: "date", min: today, value: today });
  const note = h("textarea", { placeholder: "Anything the worker should know? (flat size, timings, pets…)", maxlength: 300 });
  const hint = h("small", { class: "muted" });
  const upd = () => { const p = Number(sal.value) / w.expected_salary; hint.textContent = `Expected ${money(w.expected_salary)} · AI fair estimate ${money(r.fair_salary)} · you offer ${Math.round(p * 100)}% of expected`; };
  sal.addEventListener("input", upd); upd();
  const body = h("div", { class: "stack" },
    h("div", { class: "row" }, h("div", { class: "avatar" }, initials(w.name)), h("div", null, h("h3", { style: "margin:0" }, w.name), h("small", { class: "muted" }, `${SKILL_ICON[w.skill]} ${cap(w.skill)} · ${w.area}, ${w.city}${w.distance_km != null ? " · " + w.distance_km + " km" : ""}`))),
    h("div", { class: "meta" }, h("span", { class: "badge" }, stars(w.rating)), h("span", { class: "badge" }, `${w.experience} yrs experience`), h("span", { class: "badge" }, `${w.jobs_done} jobs`),
      w.verified === "verified" ? h("span", { class: "badge ok" }, "✔ ID verified") : h("span", { class: "badge warn" }, "ID not verified")),
    h("div", null, h("small", { class: "muted" }, "Trust score"), bar(w.trust)),
    h("p", null, w.bio || "No bio yet."), h("small", { class: "muted" }, "Languages: " + w.languages),
    w.queue >= 3 ? h("p", { class: "badge warn" }, `${w.queue} families already asked. Requests are answered in order; the worker picks one.`) : null,
    h("div", { class: "card flat stack" }, h("h3", null, "Request this worker"),
      h("div", { class: "fields" }, field("Shift", sh), field("Start date", start), field("Offer (₹ / month)", sal)), hint, field("Note", note)),
    h("h3", null, "Reviews"), r.reviews.length ? h("div", { class: "stack" }, r.reviews.map((v) => h("div", null, h("b", null, "★".repeat(v.stars)), " ", v.by, h("br"), v.text))) : h("p", { class: "muted" }, "No reviews yet."));
  modal(w.name, body, [{ label: "Send request", cls: "gold", run: async () => {
    const res = await post("/bookings", { worker_id: id, shift: sh.value, salary: Number(sal.value), start_date: start.value, note: note.value });
    toast(res.your_position > 1 ? `Request sent. You are #${res.your_position} in the queue.` : "Request sent! You are first in line.");
    onDone?.(res.booking); location.hash = "#/bookings/" + res.booking.id;
  } }], { drawer: true });
}
