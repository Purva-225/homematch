import { h, field, select, modal, money, toast, cap, figure, bar, empty, ago, SKILL_ICON } from "../ui.js";
import { get, post } from "../api.js";

export async function overview() {
  const d = await get("/admin/overview"), tot = Object.values(d.bookings).reduce((a, b) => a + b, 0) || 1;
  const maxSeg = Math.max(...d.segments.map((s) => s.count), 1);
  return h("div", { class: "stack" }, h("h1", { style: "font-size:2rem" }, "Overview"),
    h("div", { class: "grid g3" }, figure(d.users, "users"), figure(d.workers, "workers"), figure(d.customers, "customers"), figure(d.pending_verif, "ID checks waiting"), figure(d.open_tickets, "open tickets"), figure(money(d.gmv), "paid out · fees " + money(d.fees))),
    h("div", { class: "grid g2" },
      h("section", { class: "card stack" }, h("h2", null, "Bookings by status"), Object.entries(d.bookings).map(([k, v]) => h("div", null, h("div", { class: "row sp" }, cap(k), h("b", null, v)), bar(v / tot * 100, k === "completed" ? "" : "gold")))),
      h("section", { class: "card stack" }, h("h2", null, "Worker segments (K-Means)"), d.segments.map((s) => h("div", null, h("div", { class: "row sp" }, `${s.name} · avg ${money(s.avg)}`, h("b", null, s.count)), bar(s.count / maxSeg * 100)))),
      h("section", { class: "card stack" }, h("h2", null, "Supply by skill"), d.skills.map((s) => h("div", { class: "row sp" }, `${SKILL_ICON[s.skill]} ${cap(s.skill)}`, h("span", null, `${s.n} workers · avg ${money(s.avg)}`))))));
}

export async function verification({ refresh }) {
  const { items } = await get("/admin/verifications");
  const act = async (id, approve) => { await post("/admin/verifications/" + id, { approve }); toast(approve ? "Approved" : "Rejected"); refresh(); };
  return h("div", { class: "stack" }, h("h1", { style: "font-size:2rem" }, "ID verification"),
    items.length ? items.map((w) => h("div", { class: "card row sp" }, h("div", null, h("b", null, w.name), h("br"), h("small", { class: "muted" }, `${cap(w.skill)} · ${w.area}, ${w.city} · ${w.experience} yrs`)),
      h("div", { class: "row" }, h("button", { class: "btn sm gold", onClick: () => act(w.id, true) }, "Approve"), h("button", { class: "btn sm ghost", onClick: () => act(w.id, false) }, "Reject")))) : h("div", { class: "card" }, empty("Queue is empty", "No workers are waiting for verification.")));
}

export async function tickets({ refresh }) {
  const { items } = await get("/admin/tickets");
  const resolve = (t) => {
    const note = h("textarea", { placeholder: "Message to the user" }), out = select(t.booking ? [["none", "Just reply"], ["refund", "Refund customer"], ["release", "Release to worker"]] : [["none", "Just reply"]], "none");
    modal("Resolve ticket", h("div", { class: "stack" }, h("p", null, h("b", null, t.subject), h("br"), t.body), t.booking ? field("Money decision", out) : null, field("Reply", note)),
      [{ label: "Resolve", cls: "gold", run: async () => { await post(`/admin/tickets/${t.id}/resolve`, { outcome: out.value, note: note.value }); toast("Resolved"); refresh(); } }]);
  };
  return h("div", { class: "stack" }, h("h1", { style: "font-size:2rem" }, "Tickets"), items.length ? items.map((t) => h("div", { class: "card row sp" },
    h("div", null, h("span", { class: "badge " + (t.kind === "sos" ? "bad" : t.kind === "dispute" ? "warn" : "info") }, t.kind.toUpperCase()), " ", h("b", null, t.subject), h("br"), h("small", { class: "muted" }, `${t.user} · ${ago(t.at)}${t.booking ? " · booking #" + t.booking : ""}`), h("p", null, t.body)),
    t.status === "open" ? h("button", { class: "btn sm gold", onClick: () => resolve(t) }, "Resolve") : h("span", { class: "badge ok" }, "resolved"))) : h("div", { class: "card" }, empty("No tickets", "")));
}

export async function users() {
  const q = h("input", { type: "search", placeholder: "Search name or email", "aria-label": "Search users" }), list = h("div", { class: "stack" });
  const load = async () => {
    const { items } = await get("/admin/users?q=" + encodeURIComponent(q.value));
    list.replaceChildren(...(items.length ? items.map((u) => h("div", { class: "card row sp" }, h("div", null, h("b", null, u.name), " ", h("span", { class: "badge" }, u.role), h("br"), h("small", { class: "muted" }, `${u.email} · ${u.city}`)),
      h("button", { class: "btn sm " + (u.active ? "ghost" : "gold"), onClick: async (e) => { const r = await post(`/admin/users/${u.id}/toggle`); toast(r.active ? "Reactivated" : "Suspended"); load(); } }, u.active ? "Suspend" : "Reactivate"))) : [empty("No users found", "")]));
  };
  let t; q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(load, 250); });
  await load();
  return h("div", { class: "stack" }, h("h1", { style: "font-size:2rem" }, "Users"), q, list);
}
