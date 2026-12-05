import { h, field, modal, money, toast, figure, empty, bar, greeting } from "../ui.js";
import { get, post, patch } from "../api.js";
import { assistantPanel } from "./shared.js";
import { bookingCard } from "./bookings.js";

export async function home({ user, refresh }) {
  const d = await get("/worker/dashboard"), p = d.profile;
  const sw = h("input", { type: "checkbox", checked: p.available, "aria-label": "Available for new work", onChange: async () => {
    try { const r = await post("/worker/availability", { available: sw.checked }); toast(r.available ? "You are visible to customers" : "You are hidden. No new requests."); } catch (e) { sw.checked = !sw.checked; toast(e.message, true); } } });
  const gap = p.expected_salary - d.fair_salary;
  return h("div", { class: "stack" },
    h("div", { class: "row sp" }, h("div", null, h("h1", { style: "font-size:2.1rem;margin:0" }, `${greeting()}, ${user.name.split(" ")[0]}`), h("p", { class: "muted" }, "Your requests, in the order they arrived.")),
      h("label", { class: "row", style: "flex-direction:row" }, h("span", { class: "sw" }, sw, h("span")), "Taking new work")),
    h("div", { class: "grid g3" },
      h("div", { class: "card flat row" }, h("div", { class: "ring", style: `--p:${d.trust}` }, h("b", null, d.trust)), h("div", null, h("b", null, "Trust score"), h("br"), h("small", { class: "muted" }, "Verified ID, rating and jobs raise it."))),
      figure(d.requests.length, "Requests waiting", "clock", "amber"), figure(`${p.rating ? p.rating.toFixed(1) + "★" : "New"} · ${p.jobs_done}`, "Rating and jobs done", "star", "pink")),
    h("section", { class: "stack" }, h("h2", null, "Requests"), d.requests.length ? d.requests.map((b) => h("div", null, bookingCard(b, refresh), b.accept_note ? h("small", { class: "muted" }, "Customer is " + b.accept_note) : null))
      : h("div", { class: "card" }, empty("No pending requests", p.available ? "Customers will see you in search. Complete your checklist to get more." : "Turn on “Taking new work” to receive requests."))),
    d.current.length ? h("section", { class: "stack" }, h("h2", null, "Current jobs"), d.current.map((b) => bookingCard(b, refresh))) : null,
    h("div", { class: "grid g2" },
      h("section", { class: "card stack" }, h("h2", null, "Profile checklist"), d.checklist.map((c) => h("div", { class: "row" }, h("span", { class: "badge " + (c.done ? "ok" : "warn") }, c.done ? "✔" : "•"), c.label)),
        p.verified === "none" || p.verified === "rejected" ? h("button", { class: "btn gold", onClick: async () => { await post("/worker/verification"); toast("Sent to admin for review"); refresh(); } }, "Request ID verification")
          : h("span", { class: "badge " + (p.verified === "verified" ? "ok" : "warn") }, p.verified === "verified" ? "✔ ID verified" : "Verification under review"),
        h("a", { class: "btn ghost", href: "#/profile" }, "Edit profile")),
      h("section", { class: "card stack" }, h("h2", null, "Is my price fair?"), h("div", { class: "figure" }, money(d.fair_salary), h("small", { class: "muted" }, "AI estimate for your skill, experience & rating")),
        h("p", null, `You ask ${money(p.expected_salary)}. `, gap > 1500 ? "That is above typical. Expect fewer requests." : gap < -1500 ? "That is below typical. You could ask for more." : "That is in the normal range.")),
    ),
    assistantPanel(["What salary should I ask for?", "What happens if two families request me?", "When do I get paid?"]));
}

export async function earnings() {
  const d = await get("/worker/earnings");
  return h("div", { class: "stack" }, h("h1", { class: "page-title" }, "Earnings"),
    h("div", { class: "grid g3" }, figure(money(d.wallet), "In your wallet", "wallet", "green"), figure(money(d.held), "Held until the customer confirms", "lock", "violet"), figure(d.items.length, "Payments", "check", "pink")),
    h("section", { class: "card" }, h("h2", null, "Ledger"), d.items.length ? h("div", { style: "overflow-x:auto" }, h("table", { class: "ledger" },
      h("thead", null, h("tr", null, ["Date", "Customer", "Amount", "Fee", "You get", "Status"].map((t, i) => h("th", { class: i > 1 && i < 5 ? "r" : "" }, t)))),
      h("tbody", null, d.items.map((i) => h("tr", null, h("td", null, i.at), h("td", null, i.customer), h("td", { class: "r" }, money(i.amount)), h("td", { class: "r" }, "−" + money(i.fee)), h("td", { class: "r" }, h("b", null, money(i.net))),
        h("td", null, h("span", { class: "badge " + (i.status === "held" ? "warn" : i.status === "released" ? "ok" : "bad") }, i.status))))))) : empty("No earnings yet", "Your first completed job will appear here.")),
    h("p", { class: "muted" }, "Withdrawals to UPI/bank are not live in this demo; the wallet shows what you have earned."));
}
