import { h, field, modal, money, toast, cap, empty, statusBadge, select, SKILL_ICON, initials, ago } from "../ui.js";
import { get, post } from "../api.js";
import { S } from "../state.js";

const REASONS = [["quality", "The quality of work was not good"], ["punctuality", "Often late or absent"], ["behaviour", "Behaviour or attitude"], ["trust", "A trust or safety concern"],
  ["price", "It was too expensive for me"], ["fit", "Their skills did not fit what I need"], ["no_longer_needed", "I no longer need help"], ["other", "Something else"]];
export const PAY_LABEL = { created: "Payment pending", failed: "Payment failed", held: "Held safely", released: "Paid to worker", refunded: "Refunded", refund_due: "Refund in progress" };
export const PAY_TONE = { created: "warn", failed: "bad", held: "warn", released: "ok", refunded: "info", refund_due: "info" };
export const monthName = (ym) => new Date(ym + "-01T00:00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" });
const STEPS = ["Requested", "Accepted", "Paid & active", "Completed"];
const AT = { requested: 0, countered: 0, accepted: 1, active: 2, completed: 3 };

const ACTIONS = {
  accept: { label: "Accept", cls: "gold", confirm: (b) => `Accept ${b.other.name}'s request at ${money(b.offered)}/month? Other overlapping requests will be closed automatically.` },
  counter: { label: "Counter offer", cls: "ghost", ask: "amount" },
  decline: { label: "Decline", cls: "ghost", ask: "reason" },
  cancel: { label: "Cancel", cls: "ghost", ask: "reason", danger: true },
  accept_counter: { label: "Accept counter offer", cls: "gold", confirm: (b) => `Accept ${money(b.counter)}/month?` },
  pay: { label: "Pay & confirm", cls: "gold", confirm: (b) => `Pay ${money(b.final)}? It is held safely and released to ${b.other.name} only when you confirm the work is done.` },
  confirm_complete: { label: "Confirm work done", cls: "gold", confirm: (b) => `Release ${money(b.payment?.amount)} to ${b.other.name}?` },
  report_issue: { label: "Report an issue", cls: "ghost", ask: "reason" },
  review: { label: "Leave a review", cls: "gold", ask: "review" },
};

/** Sends the browser to Razorpay's hosted checkout with the signed fields the server prepared. */
function goToCheckout({ action, fields }) {
  const f = h("form", { method: "POST", action, style: "display:none" }, Object.entries(fields).map(([k, v]) => h("input", { type: "hidden", name: k, value: v })));
  document.body.append(f); f.submit();
}

function runAction(b, key, done) {
  const a = ACTIONS[key]; let extra = () => ({});
  let body;
  if (a.ask === "amount") { const i = h("input", { type: "number", min: 1000, step: 100, value: b.offered, "aria-label": "Counter amount" }); body = field("Your counter (₹ / month)", i); extra = () => ({ amount: Number(i.value) }); }
  else if (a.ask === "reason" && key === "cancel") {
    const sel = select([["", "Choose a reason"], ...REASONS], ""), i = h("textarea", { placeholder: "Anything else? (optional)", maxlength: 200 });
    const engaged = b.status === "accepted" || b.status === "active";
    body = h("div", { class: "stack" }, engaged ? h("p", { class: "muted" }, "Your answer helps us suggest a better match next time.") : null, field(engaged ? "Why are you ending this?" : "Reason", sel), field("Note", i));
    extra = () => ({ reason: i.value, reason_code: sel.value || undefined });
  } else if (a.ask === "reason") { const i = h("textarea", { placeholder: "Reason (optional)", maxlength: 200 }); body = field(key === "report_issue" ? "What went wrong?" : "Reason", i); extra = () => ({ reason: i.value }); }
  else if (a.ask === "review") {
    let n = 5; const row = h("div", { class: "chips" }), t = h("textarea", { placeholder: "How was the work?", maxlength: 300 });
    const draw = () => row.replaceChildren(...[1, 2, 3, 4, 5].map((i) => h("button", { type: "button", class: "chip", "aria-pressed": i <= n, "aria-label": i + " stars", onClick: () => { n = i; draw(); } }, "★")));
    draw();
    const asp = {}; const aspRow = (k, l) => { const s = select([["", "–"], [5, "Excellent"], [4, "Good"], [3, "Okay"], [2, "Poor"], [1, "Bad"]], ""); asp[k] = s; return field(l, s); };
    body = h("div", { class: "stack" }, row, h("div", { class: "fields" }, aspRow("punctuality", "On time"), aspRow("quality", "Quality of work"), aspRow("behaviour", "Behaviour")), t);
    extra = () => ({ stars: n, text: t.value, ...Object.fromEntries(Object.entries(asp).filter(([, s]) => s.value).map(([k, s]) => [k, Number(s.value)])) });
  } else if (key === "pay" && S.meta.pay_mode === "razorpay") {
    body = h("div", { class: "stack" }, h("p", { style: "margin:0" }, `You will go to Razorpay's secure page to pay ${money(b.final)}. When you finish, you come straight back to HomeMatch.`),
      h("small", { class: "muted" }, "The money is held safely and goes to " + b.other.name + " only after you confirm the work is done."),
      b.payment?.status === "failed" ? h("p", { class: "badge bad" }, "Last attempt failed" + (b.payment.failure ? ": " + b.payment.failure : "") + ". You were not charged.") : null);
  } else body = h("p", null, a.confirm(b));
  modal(a.label, body, [{ label: key === "pay" && S.meta.pay_mode === "razorpay" ? `Pay ${money(b.final)} securely` : a.label, cls: a.danger ? "clay" : "gold", run: async () => {
    if (key === "pay" && S.meta.pay_mode === "razorpay") { goToCheckout(await post(`/bookings/${b.id}/pay/start`)); return false; }
    await post(`/bookings/${b.id}/action`, { action: key, ...extra() }); toast("Done"); done();
  } }]);
}

export function bookingCard(b, done, { detail = false } = {}) {
  const role = S.user.role, step = AT[b.status];
  const bad = step == null;
  const price = b.final || b.counter || b.offered;
  return h("article", { class: "card", id: "b" + b.id },
    h("div", { class: "row sp" },
      h("div", { class: "row" }, h("div", { class: "avatar" }, initials(b.other.name)),
        h("div", null, h("b", null, b.other.name), h("br"), h("small", { class: "muted" }, `${SKILL_ICON[b.skill] || ""} ${cap(b.skill)} · ${cap(b.shift)} · from ${b.start_date} · ${b.other.area}`))),
      statusBadge(b.status)),
    bad ? h("p", { class: "badge bad" }, b.status_note || (b.status === "disputed" ? "Support is reviewing this booking." : cap(b.status)))
      : h("ol", { class: "steps" }, STEPS.map((s, i) => h("li", { class: i < step ? "done" : i === step ? "now" : "" }, s))),
    h("div", { class: "row sp" }, h("div", null, h("span", { class: "figure", style: "font-size:1.5rem" }, money(price)), h("small", { class: "muted" }, " /month"),
      b.counter && b.status === "countered" ? h("small", { class: "muted" }, ` · you offered ${money(b.offered)}`) : null),
      role === "worker" && b.queue_pos ? h("span", { class: "badge warn", title: "Earliest request first" }, `#${b.queue_pos} in your queue`) : null),
    h("div", { class: "chips" }, h("span", { class: "tag" }, ({ full: "Full time", half: "Half day", ondemand: "On demand" })[b.hire_type] || "Full time"), b.hours ? h("span", { class: "tag" }, b.hours + " hrs / day") : null,
      b.other.society ? h("span", { class: "tag" }, "🏢 " + b.other.society) : null, ...(b.needs || []).map((k) => h("span", { class: "tag" }, (S.meta.needs[k] || k)))),
    b.other.hm_id ? h("div", { class: "card flat idcard" }, h("b", null, "Check each other's ID once, when you meet"),
      h("div", { class: "row sp" }, h("span", null, role === "customer" ? "Worker ID" : "Family ID", h("br"), h("b", { class: "mono" }, b.other.hm_id), b.other.id_verified ? h("span", { class: "badge ok", style: "margin-left:.4rem" }, "✔ ID verified") : role === "customer" ? h("span", { class: "badge warn", style: "margin-left:.4rem" }, "ID not verified yet") : null),
        h("span", null, "Your ID", h("br"), h("b", { class: "mono" }, S.user.hm_id)))) : null,
    b.note ? h("p", { class: "muted" }, "“" + b.note + "”") : null,
    b.payment ? h("p", null, h("span", { class: "badge " + PAY_TONE[b.payment.status] }, PAY_LABEL[b.payment.status] || b.payment.status), " ", money(b.payment.amount), b.payment.period ? h("small", { class: "muted" }, " · salary for " + monthName(b.payment.period)) : null,
      b.payment.status === "failed" && b.payment.failure ? h("small", { class: "muted", style: "display:block" }, b.payment.failure) : null) : null,
    b.other.phone ? h("p", null, "📞 ", h("a", { href: "tel:" + b.other.phone }, b.other.phone)) : null,
    b.status === "countered" && role === "customer" ? h("p", { class: "badge info" }, `${b.other.name} asks ${money(b.counter)}/month`) : null,
    h("div", { class: "row", style: "margin-top:.5rem" }, b.actions.map((k) => h("button", { class: "btn sm " + (ACTIONS[k].cls || ""), onClick: () => runAction(b, k, done) }, ACTIONS[k].label)),
      h("a", { class: "btn sm ghost", href: "#/messages/" + b.other.id }, "Message"),
      role === "customer" ? h("a", { class: "btn sm ghost", href: "#/find/" + b.other.id }, "Profile") : null),
    detail ? h("small", { class: "muted" }, "Requested " + ago(b.created_at)) : null);
}

export async function bookings({ args, refresh }) {
  const all = (await get("/bookings")).bookings;
  const OPEN = ["requested", "countered", "accepted", "active"];
  let tab = "open"; const list = h("div", { class: "stack" });
  const focus = Number(args[0]) || 0;
  const draw = () => {
    const rows = all.filter((b) => (tab === "open") === OPEN.includes(b.status));
    list.replaceChildren(...(rows.length ? rows.map((b) => bookingCard(b, refresh, { detail: b.id === focus })) : [empty(tab === "open" ? "No open bookings" : "Nothing here yet", tab === "open" && S.user.role === "customer" ? "Find a worker and send your first request." : "", tab === "open" && S.user.role === "customer" ? h("a", { class: "btn gold", href: "#/find" }, "Find help") : null)]));
    tabs.querySelectorAll("button").forEach((x) => x.setAttribute("aria-selected", x.dataset.t === tab));
  };
  const tabs = h("div", { class: "tabs", role: "tablist" }, [["open", `Open (${all.filter((b) => OPEN.includes(b.status)).length})`], ["past", "Past"]].map(([k, l]) => h("button", { role: "tab", "data-t": k, onClick: () => { tab = k; draw(); } }, l)));
  const hit = all.find((b) => b.id === focus); if (hit && !OPEN.includes(hit.status)) tab = "past";
  draw();
  if (focus) setTimeout(() => document.getElementById("b" + focus)?.scrollIntoView({ block: "center" }), 60);
  return h("div", { class: "stack" }, h("h1", { class: "page-title" }, S.user.role === "worker" ? "Jobs" : "Bookings"), tabs, list);
}
