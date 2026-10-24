import { h, field, select, modal, toast, empty, ago, icon } from "../ui.js";
import { get, post } from "../api.js";
import { S } from "../state.js";

const FAQ = {
  customer: [["How do I pick the right worker?", "Use Find help: results are ranked by distance, salary fit, rating and experience. The percentage bar shows the chance she says yes at your budget."],
    ["Many people want the same worker. What happens?", "Requests queue in order of time. The worker picks one; the first accepted request takes the shift and others are closed automatically."],
    ["Is my money safe?", "Yes: it is held until you confirm the work is done. See Payments → Where is my money?"],
    ["Why can't I see the worker's phone?", "Numbers are shared only when the booking is active, to protect both sides from off-platform deals."]],
  worker: [["How do I get more requests?", "Get ID-verified, add a bio, keep availability on, and price near the AI fair salary shown on your Home."],
    ["When do I get paid?", "When the customer confirms the work, the money moves to your wallet (minus a 2% fee). Withdrawals to UPI are coming soon."],
    ["Two families asked at once. What now?", "They appear in your queue, earliest first, with distance and offer. Accept one; overlapping ones close automatically."],
    ["A customer is rude or unsafe.", "Press SOS below. Our team sees your area and phone immediately."]],
};

export async function support({ refresh, user }) {
  const { items } = await get("/tickets");
  const subj = h("input", { placeholder: "Short subject", maxlength: 120 }), bodyT = h("textarea", { placeholder: "Tell us what happened", maxlength: 600 });
  const kind = select([["help", "General help"], ["payment", "Payment question"]], "help");
  return h("div", { class: "stack" }, h("h1", { style: "font-size:2rem" }, "Help & support"),
    h("button", { class: "sos", onClick: () => modal("Send an SOS?", h("p", null, "We alert our team with your area and phone. If you are in danger, call 112 right now."), [{ label: "Send SOS", cls: "clay", run: async () => { const r = await post("/sos", {}); toast(r.message); refresh(); } }]) }, "🚨 SOS — I need urgent help"),
    h("div", { class: "grid g2" },
      h("section", { class: "card stack" }, h("h2", null, "Ask support"), field("Topic", kind), field("Subject", subj), field("Details", bodyT),
        h("button", { class: "btn gold", onClick: async () => { try { await post("/tickets", { kind: kind.value, subject: subj.value, body: bodyT.value }); toast("Ticket sent. We reply here."); refresh(); } catch (e) { toast(e.message, true); } } }, "Send")),
      h("section", { class: "card" }, h("h2", null, "Quick answers"), FAQ[user.role].map(([q, a]) => h("details", { class: "faq" }, h("summary", null, q), h("p", null, a))))),
    h("section", { class: "card" }, h("h2", null, "Your tickets"), items.length ? h("div", { class: "stack" }, items.map((t) => h("div", null, h("div", { class: "row sp" }, h("b", null, t.subject), h("span", { class: "badge " + (t.status === "open" ? "warn" : "ok") }, t.kind === "sos" && t.status === "open" ? "SOS · team alerted" : t.status)),
      h("small", { class: "muted" }, ago(t.at)), t.resolution ? h("p", { class: "badge ok" }, "Reply: " + t.resolution) : null))) : empty("No tickets", "Anything you send appears here.")));
}
