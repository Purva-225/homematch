import { h, icon, field, select, modal, money, toast, cap, figure, bar, empty, ago, avatar, SKILL_ICON } from "../ui.js";
import { get, post } from "../api.js";

const actIcon = (t) => (t.startsWith("New") ? ["users", "violet"] : t.startsWith("Booking") ? ["cal", "blue"] : t.startsWith("Ticket") ? ["ticket", "amber"] : ["star", "pink"]);

export async function overview() {
  const d = await get("/admin/overview"), tot = Object.values(d.bookings).reduce((a, b) => a + b, 0) || 1;
  const v = d.verif, wt = Math.max(d.workers, 1), pct = (n) => ((n || 0) / wt) * 100;
  const donut = h("div", { class: "donut", role: "img", "aria-label": `${v.verified || 0} of ${d.workers} workers verified`, style: `--a:${pct(v.verified)};--b:${pct(v.pending)};--c:${pct(v.rejected)}` }, h("b", null, h("span", null, d.workers, h("small", null, "Workers"))));
  const maxSeg = Math.max(...d.segments.map((s) => s.count), 1);
  return h("div", { class: "stack" },
    h("div", null, h("h1", null, "Admin Dashboard"), h("p", { class: "muted" }, "Overview of users, verification, bookings and support.")),
    h("div", { class: "grid g4" }, figure(d.users, "Total users", "users", "violet"), figure(v.verified || 0, "Verified workers", "shield", "green"), figure(d.pending_verif, "Pending verification", "clock", "amber"), figure(tot, "Total bookings", "cal", "pink")),
    h("div", { class: "grid g2" },
      h("section", { class: "card" }, h("h2", null, "Recent activity"), d.recent.length ? d.recent.map((e) => { const [ic, tone] = actIcon(e.text);
        return h("div", { class: "act" }, h("div", { class: "ico " + tone, style: "display:grid;place-items:center" }, icon(ic)), h("div", { class: "grow" }, h("b", null, e.text), h("br"), h("small", { class: "muted" }, e.sub)), h("small", { class: "muted" }, ago(e.at))); }) : empty("No activity yet", "")),
      h("section", { class: "card" }, h("h2", null, "Verification status"),
        h("div", { class: "row", style: "gap:1.5rem;margin-top:.8rem" }, donut,
          h("div", { class: "legend" }, [["var(--green)", "Verified", v.verified], ["var(--amber)", "Pending", v.pending], ["var(--red)", "Rejected", v.rejected], ["#eadccd", "Not requested", v.none]].map(([c, l, n]) => h("div", null, h("i", { style: `background:${c}` }), `${l}: `, h("b", null, n || 0))))))),
    h("div", { class: "grid g2" },
      h("section", { class: "card stack" }, h("h2", null, "Bookings by status"), Object.entries(d.bookings).map(([k, n]) => h("div", null, h("div", { class: "row sp" }, cap(k), h("b", null, n)), bar(n / tot * 100, k === "completed" ? "" : "pinkbar")))),
      h("section", { class: "card stack" }, h("h2", null, "Worker segments"), d.segments.map((s) => h("div", null, h("div", { class: "row sp" }, `${s.name} · avg ${money(s.avg)}`, h("b", null, s.count)), bar(s.count / maxSeg * 100, "pinkbar"))))),
    h("div", { class: "grid g3" }, figure(money(d.gmv), "Paid out to workers", "wallet", "green"), figure(money(d.fees), "Platform fees earned", "spark", "pink"), figure(d.open_tickets, "Open tickets", "ticket", "amber")),
    h("section", { class: "card stack" }, h("h2", null, "Supply by skill"), d.skills.map((s) => h("div", { class: "row sp" }, `${SKILL_ICON[s.skill]} ${cap(s.skill)}`, h("span", null, `${s.n} workers · average ${money(s.avg)}`)))));
}

export async function verification({ refresh }) {
  const { items } = await get("/admin/verifications");
  const act = async (id, approve) => { await post("/admin/verifications/" + id, { approve }); toast(approve ? "Approved" : "Rejected"); refresh(); };
  return h("div", { class: "stack" }, h("h1", null, "ID verification"),
    items.length ? items.map((w) => h("div", { class: "card row sp" }, h("div", { class: "row" }, avatar(w.name, w.id), h("div", null, h("b", null, w.name), h("br"), h("small", { class: "muted" }, `${cap(w.skill)} · ${w.area}, ${w.city} · ${w.experience} yrs`))),
      h("div", { class: "row" }, h("button", { class: "btn sm", onClick: () => act(w.id, true) }, "Approve"), h("button", { class: "btn sm ghost", onClick: () => act(w.id, false) }, "Reject")))) : h("div", { class: "card" }, empty("Queue is empty", "No workers are waiting for verification.")));
}

export async function tickets({ refresh }) {
  const { items } = await get("/admin/tickets");
  const resolve = (t) => {
    const note = h("textarea", { placeholder: "Message to the user" }), out = select(t.booking ? [["none", "Just reply"], ["refund", "Refund customer"], ["release", "Release to worker"]] : [["none", "Just reply"]], "none");
    modal("Resolve ticket", h("div", { class: "stack" }, h("p", null, h("b", null, t.subject), h("br"), t.body), t.booking ? field("Money decision", out) : null, field("Reply", note)),
      [{ label: "Resolve", run: async () => { await post(`/admin/tickets/${t.id}/resolve`, { outcome: out.value, note: note.value }); toast("Resolved"); refresh(); } }]);
  };
  return h("div", { class: "stack" }, h("h1", null, "Tickets"), items.length ? items.map((t) => h("div", { class: "card row sp" },
    h("div", null, h("span", { class: "badge " + (t.kind === "sos" ? "bad" : t.kind === "dispute" ? "warn" : "info") }, t.kind.toUpperCase()), " ", h("b", null, t.subject), h("br"), h("small", { class: "muted" }, `${t.user} · ${ago(t.at)}${t.booking ? " · booking #" + t.booking : ""}`), h("p", null, t.body)),
    t.status === "open" ? h("button", { class: "btn sm", onClick: () => resolve(t) }, "Resolve") : h("span", { class: "badge ok" }, "resolved"))) : h("div", { class: "card" }, empty("No tickets", "Support tickets and SOS alerts appear here.")));
}

export async function users() {
  const q = h("input", { type: "search", placeholder: "Search by name or email", "aria-label": "Search users" }), list = h("div", { class: "stack" });
  const load = async () => {
    const { items } = await get("/admin/users?q=" + encodeURIComponent(q.value));
    list.replaceChildren(...(items.length ? items.map((u) => h("div", { class: "card row sp" }, h("div", { class: "row" }, avatar(u.name, u.id), h("div", null, h("b", null, u.name), " ", h("span", { class: "badge" }, u.role), h("br"), h("small", { class: "muted" }, `${u.email} · ${u.city}`))),
      h("button", { class: "btn sm " + (u.active ? "ghost" : ""), onClick: async () => { const r = await post(`/admin/users/${u.id}/toggle`); toast(r.active ? "Reactivated" : "Suspended"); load(); } }, u.active ? "Suspend" : "Reactivate"))) : [empty("No users found", "")]));
  };
  let t; q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(load, 250); });
  await load();
  return h("div", { class: "stack" }, h("h1", null, "Users"), q, list);
}

export async function risk({ refresh }) {
  const { items } = await get("/admin/risk");
  const mark = async (id, outcome) => { await post("/admin/risk/" + id, { outcome }); toast("Saved"); refresh(); };
  return h("div", { class: "stack" }, h("h1", null, "Risk review"), h("p", { class: "muted" }, "Requests that looked unusual. Your decision helps future checks."),
    items.length ? items.map((r) => h("div", { class: "card row sp" },
      h("div", null, h("span", { class: "badge " + (r.action === "block" ? "bad" : "warn") }, r.action === "block" ? "Stopped" : "Needs a look"), " ", h("b", null, `${r.user} · risk ${r.score}/100`), h("br"),
        h("small", { class: "muted" }, `${cap(r.kind)}${r.booking_id ? " · booking #" + r.booking_id : ""} · ${ago(r.at)}${r.signals ? " · " + r.signals.replaceAll("_", " ") : ""}`)),
      r.outcome ? h("span", { class: "badge " + (r.outcome === "confirmed" ? "bad" : "ok") }, r.outcome === "confirmed" ? "Confirmed risky" : "Cleared")
        : h("div", { class: "row" }, h("button", { class: "btn sm ghost", onClick: () => mark(r.id, "cleared") }, "Looks fine"), h("button", { class: "btn sm", onClick: () => mark(r.id, "confirmed") }, "Confirm risky")))) : h("div", { class: "card" }, empty("Nothing to review", "Unusual requests will show up here.")));
}
