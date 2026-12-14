import { h, field, select, modal, money, toast, figure, empty, bar, greeting } from "../ui.js";
import { get, post, patch } from "../api.js";
import { assistantPanel } from "./shared.js";
import { bookingCard } from "./bookings.js";

export async function home({ user, refresh }) {
  const d = await get("/worker/dashboard"), p = d.profile;
  const sw = h("input", { type: "checkbox", checked: p.available, "aria-label": "Available for new work", onChange: async () => {
    try { const r = await post("/worker/availability", { available: sw.checked }); toast(r.available ? "You are visible to customers" : "You are hidden. No new requests."); } catch (e) { sw.checked = !sw.checked; toast(e.message, true); } } });
  const gap = p.expected_salary - d.fair_salary;
  const open = await get("/worker/openings").catch(() => null);
  return h("div", { class: "stack" },
    h("div", { class: "row sp" }, h("div", null, h("h1", { style: "font-size:2.1rem;margin:0" }, `${greeting()}, ${user.name.split(" ")[0]}`), h("p", { class: "muted" }, "Your requests, in the order they arrived.")),
      h("label", { class: "row", style: "flex-direction:row" }, h("span", { class: "sw" }, sw, h("span")), "Taking new work")),
    h("div", { class: "grid g3" },
      h("div", { class: "card flat row" }, h("div", { class: "ring", style: `--p:${d.trust}` }, h("b", null, d.trust)), h("div", null, h("b", null, "Trust score"), h("br"), h("small", { class: "muted" }, "Verified ID, rating and jobs raise it."))),
      figure(d.requests.length, "Requests waiting", "clock", "amber"), figure(`${p.rating ? p.rating.toFixed(1) + "★" : "New"} · ${p.jobs_done}`, "Rating and jobs done", "star", "pink")),
    open ? h("section", { class: "card stack" }, h("h2", null, "Near your work"), h("p", { style: "margin:0" }, open.message),
      open.nearby.length ? h("div", { class: "chips" }, open.nearby.map((n) => h("span", { class: "tag" }, `${n.society}: ${n.families} ${n.families === 1 ? "family" : "families"} need help`))) : null,
      !open.society ? h("a", { class: "btn ghost sm", href: "#/profile" }, "Add my apartment") : null) : null,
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

export async function earnings({ args }) {
  const month = (args && args[0]) || "";
  const d = await get("/worker/earnings" + (month ? "?month=" + month : ""));
  const label = (m) => new Date(m + "-01T00:00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  const sel = select(d.months.map((m) => [m, label(m)]), d.month, { "aria-label": "Month" });
  sel.addEventListener("change", () => { location.hash = "#/earnings/" + sel.value; });
  const table = (rows) => h("div", { style: "overflow-x:auto" }, h("table", { class: "ledger" },
    h("thead", null, h("tr", null, ["Date", "Family", "Apartment", "Amount", "Fee", "You get", "Payment"].map((t, i) => h("th", { class: i > 2 && i < 6 ? "r" : "" }, t)))),
    h("tbody", null, rows.map((i) => h("tr", null, h("td", null, i.at), h("td", null, i.customer), h("td", null, i.society || "–"), h("td", { class: "r" }, money(i.amount)), h("td", { class: "r" }, "−" + money(i.fee)),
      h("td", { class: "r" }, h("b", null, money(i.net))), h("td", null, h("span", { class: "badge " + (i.status === "held" ? "warn" : i.status === "released" ? "ok" : "bad") }, i.status === "released" ? "Transferred" : i.status === "held" ? "Held safely" : "Refunded")))))));
  return h("div", { class: "stack" }, h("div", { class: "row sp" }, h("h1", { class: "page-title", style: "margin:0" }, "Earnings"), h("div", { style: "min-width:190px" }, sel)),
    h("div", { class: "grid g3" }, figure(money(d.month_total), `Total earning in ${label(d.month)}`, "wallet", "green"), figure(money(d.month_paid), "Monthly payments received", "check", "pink"), figure(money(d.month_held), "Held until the family confirms", "lock", "violet")),
    h("section", { class: "card stack" }, h("h2", null, label(d.month)), d.month_items.length ? table(d.month_items) : empty("No payments this month", "When a family pays for your work, it shows here.")),
    h("div", { class: "grid g2" }, figure(money(d.wallet), "In your wallet (all time)", "wallet", "green"), figure(d.items.length, "Payments so far", "check", "pink")),
    h("p", { class: "muted" }, "Withdrawals to UPI/bank are not live in this demo; the wallet shows what you have earned."));
}

const MONTHS = (ym, n) => { const [y, m] = ym.split("-").map(Number), d = new Date(y, m - 1 + n, 1); return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0"); };

export async function calendar({ args }) {
  let ym = (args && args[0]) || new Date().toISOString().slice(0, 7);
  const d = await get("/worker/calendar?month=" + ym);
  const picked = new Set(), grid = h("div", { class: "cal", role: "grid" });
  const soc = h("input", { value: d.society, placeholder: "Apartment for these days (optional)", maxlength: 80, "aria-label": "Apartment for the selected days" });
  const info = h("small", { class: "muted" }, "Tap days to select them, then mark them.");
  const first = new Date(ym + "-01T00:00:00").getDay();            // 0 = Sunday
  const draw = () => {
    grid.replaceChildren(...["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((w) => h("div", { class: "dow" }, w)), ...Array.from({ length: first }, () => h("div")),
      ...d.days.map((x) => h("button", { type: "button", class: `day ${x.status}` + (picked.has(x.date) ? " sel" : ""), "aria-pressed": picked.has(x.date), "aria-label": `${x.date}, ${x.status === "off" ? "day off" : "working"}`,
        onClick: () => { picked.has(x.date) ? picked.delete(x.date) : picked.add(x.date); info.textContent = picked.size ? `${picked.size} day(s) selected` : "Tap days to select them, then mark them."; draw(); } },
        h("b", null, Number(x.date.slice(8))), x.status === "off" ? h("small", null, "Off") : x.society ? h("small", null, x.society) : null)));
  };
  draw();
  const mark = (status) => async () => {
    if (!picked.size) { toast("Select some days first.", true); return; }
    try { await post("/worker/calendar", { dates: [...picked], status, society: status === "work" ? soc.value : "" }); toast("Calendar updated"); location.hash = "#/calendar/" + ym; window.dispatchEvent(new Event("hashchange")); } catch (e) { toast(e.message, true); }
  };
  const quick = (label, test) => h("button", { type: "button", class: "btn ghost sm", onClick: () => { d.days.filter((x) => test(new Date(x.date + "T00:00:00").getDay())).forEach((x) => picked.add(x.date)); info.textContent = `${picked.size} day(s) selected`; draw(); } }, label);
  const title = new Date(ym + "-01T00:00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  return h("div", { class: "stack" }, h("h1", { class: "page-title" }, "Job calendar"),
    h("div", { class: "grid g3" }, figure(d.working, "Working days this month", "cal", "green"), figure(d.off, "Days off", "clock", "amber"), figure(d.homes.length || "–", d.homes.length ? "Apartments: " + d.homes.join(", ") : "No active job yet", "pin", "pink")),
    h("section", { class: "card stack" },
      h("div", { class: "row sp" }, h("button", { class: "btn ghost sm", onClick: () => { location.hash = "#/calendar/" + MONTHS(ym, -1); } }, "‹ Previous"), h("h2", { style: "margin:0" }, title),
        h("button", { class: "btn ghost sm", onClick: () => { location.hash = "#/calendar/" + MONTHS(ym, 1); } }, "Next ›")),
      grid,
      h("div", { class: "row", style: "gap:.5rem;flex-wrap:wrap" }, h("span", { class: "badge ok" }, "Working"), h("span", { class: "badge warn" }, "Off"), quick("Select all Sundays", (w) => w === 0), quick("Select all Saturdays", (w) => w === 6),
        h("button", { class: "btn ghost sm", onClick: () => { picked.clear(); info.textContent = "Tap days to select them, then mark them."; draw(); } }, "Clear")),
      info, field("Where will you work on these days?", soc),
      h("div", { class: "row" }, h("button", { class: "btn gold", onClick: mark("off") }, "Mark as day off"), h("button", { class: "btn ghost", onClick: mark("work") }, "Mark as working"))));
}
