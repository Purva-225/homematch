import { h, icon, brandGlyph, toast, skeleton, empty, ago, modal } from "./ui.js";
import { get, post } from "./api.js";
import { S } from "./state.js";
import { askLocation, askedLocation } from "./location.js";
import { openMenu } from "./menu.js";

const NAV = {
  customer: [["home", "Home", "home", "customer"], ["find", "Find Workers", "search", "customer"], ["bookings", "Bookings", "cal", "bookings"],
    ["messages", "Messages", "chat", "messages"], ["payments", "Payments", "wallet", "customer"], ["support", "Help", "help", "support"], ["profile", "Profile", "user", "profile"]],
  worker: [["home", "Home", "home", "worker"], ["bookings", "Jobs", "cal", "bookings"], ["messages", "Messages", "chat", "messages"],
    ["calendar", "Calendar", "cal", "worker"], ["earnings", "Earnings", "wallet", "worker"], ["support", "Help", "help", "support"], ["profile", "Profile", "user", "profile"]],
  admin: [["overview", "Dashboard", "grid", "admin"], ["users", "Users", "users", "admin"], ["verification", "Verification", "shield", "admin"], ["tickets", "Tickets", "ticket", "admin"], ["risk", "Risk review", "shield", "admin"]],
};
const loaders = {
  customer: () => import("./pages/customer.js"), worker: () => import("./pages/worker.js"), admin: () => import("./pages/admin.js"),
  bookings: () => import("./pages/bookings.js"), messages: () => import("./pages/messages.js"),
  support: () => import("./pages/support.js"), profile: () => import("./pages/profile.js"),
};
const app = document.getElementById("app");
let token = 0;

try { const t = localStorage.getItem("hm-theme2"); document.documentElement.dataset.theme = t || "light"; } catch { /* private mode */ }

async function boot() {
  try { [S.meta, { user: S.user }] = await Promise.all([get("/meta"), get("/auth/me")]); }
  catch (e) { app.replaceChildren(h("main", null, empty("Cannot reach HomeMatch", e.message, h("button", { class: "btn", onClick: () => location.reload() }, "Retry")))); return; }
  route();
}

window.addEventListener("hashchange", route);
window.addEventListener("hm:unauth", () => { if (S.user) { S.user = null; toast("Session ended. Please log in again.", true); route(); } });

export const wordmark = () => h("a", { class: "brand", href: "#" }, brandGlyph(), h("span", null, "Home", h("b", null, "Match")));

function shell(content, current) {
  const nav = NAV[S.user.role], admin = S.user.role === "admin";
  const prof = (e) => { e.preventDefault(); openMenu(e.currentTarget, { onChange: route }); };
  const link = ([p, label]) => h("a", { href: "#/" + p, "aria-current": p === current ? "page" : null, "aria-haspopup": p === "profile" ? "menu" : null, onClick: p === "profile" ? prof : null }, label);
  const mk = ([p, label, ic]) => h("a", { href: "#/" + p, "aria-current": p === current ? "page" : null, onClick: p === "profile" ? prof : null }, icon(ic), label);
  const many = nav.length > 5, rest = nav.slice(4);
  const tabs = (many ? nav.slice(0, 4) : nav).map(mk);
  if (many) tabs.push(h("a", { href: "#", "aria-current": rest.some((r) => r[0] === current) ? "page" : null, onClick: (e) => { e.preventDefault();
    const m = modal("More", h("div", { class: "stack" }, rest.map(([p, label, ic]) => h("a", { class: "btn ghost", href: "#/" + p, onClick: (e) => { m.close(); if (p === "profile") { e.preventDefault(); openMenu(document.querySelector(".tabbar"), { onChange: route }); } } }, icon(ic), label))), []); } }, icon("grid"), "More"));
  const dot = h("span", { class: "dot", hidden: true });
  const bell = h("button", { class: "ib", "aria-label": "Notifications", onClick: () => togglePanel(bell, dot) }, icon("bell"), dot);
  const theme = h("button", { class: "ib", "aria-label": "Toggle light or dark mode", onClick: () => {
    const d = document.documentElement, next = (d.dataset.theme || "dark") === "dark" ? "light" : "dark";
    d.dataset.theme = next; try { localStorage.setItem("hm-theme2", next); } catch { /* ignore */ }
  } }, icon("moon"));
  const out = h("button", { class: "ib", "aria-label": "Log out", title: "Log out", onClick: async () => { await post("/auth/logout"); S.user = null; try { sessionStorage.removeItem("hm-loc"); } catch { /* ignore */ } location.hash = ""; route(); } }, icon("out"));
  refreshDot(dot);
  const where = S.user.role === "customer" ? h("button", { class: "loc", title: "Change where you are looking for help", "aria-label": "Change location", onClick: () => askLocation({ force: true, onDone: route }) },
    icon("pin"), h("span", null, `${S.user.society ? S.user.society + ", " : ""}${S.user.area}, ${S.user.city}`)) : null;
  const body = admin
    ? h("div", { class: "adm" }, h("aside", { class: "side", "aria-label": "Admin menu" }, nav.map(([p, label, ic]) => h("a", { href: "#/" + p, "aria-current": p === current ? "page" : null }, icon(ic), label))), h("div", { class: "sheet" }, content))
    : content;
  return h("div", null,
    h("header", { class: "top" }, h("a", { class: "brand", href: "#/" + nav[0][0] }, brandGlyph(), h("span", null, "Home", h("b", null, "Match"))),
      admin ? null : h("nav", { class: "nav", "aria-label": "Main" }, nav.map(link)),
      h("div", { class: "tools" }, where, admin ? h("span", { class: "muted", style: "font-size:.85rem" }, S.user.name) : null, theme, bell, admin ? out : null)),
    h("main", { id: "view" }, body),
    h("nav", { class: "tabbar", "aria-label": "Main" }, tabs));
}

async function refreshDot(dot) {
  try { const r = await get("/notifications"); dot.textContent = r.unread; dot.hidden = !r.unread; } catch { /* ignore */ }
}
async function togglePanel(btn, dot) {
  const old = document.querySelector(".panel"); if (old) { old.remove(); return; }
  const p = h("div", { class: "panel" }, h("p", { class: "muted", style: "padding:1rem" }, "Loading…"));
  btn.closest("header").append(p);
  try {
    const r = await get("/notifications");
    p.replaceChildren(...(r.items.length ? r.items.map((n) => h("a", { href: n.link || "#", class: n.read ? "" : "unread", onClick: () => p.remove() }, n.text, h("br"), h("small", { class: "muted" }, ago(n.at))))
      : [h("p", { class: "muted", style: "padding:1rem" }, "No notifications yet.")]));
    if (r.unread) { await post("/notifications/read"); dot.hidden = true; }
  } catch (e) { p.textContent = e.message; }
}

async function route() {
  const my = ++token;
  document.querySelector(".panel")?.remove();
  if (!S.user) {
    const m = await import("./pages/landing.js");
    app.replaceChildren(m.default({ onAuth: (u) => {
      S.user = u; let go = NAV[u.role][0][0];
      try { if (u.role === "customer" && sessionStorage.getItem("hm-landing")) { go = "find"; sessionStorage.removeItem("hm-landing"); } } catch { /* ignore */ }
      location.hash = "#/" + go; route();
    } }));
    return;
  }
  const nav = NAV[S.user.role];
  const [seg, ...args] = location.hash.replace(/^#\/?/, "").split("/");
  const entry = nav.find((n) => n[0] === seg) || nav[0];
  if (entry[0] !== seg) { history.replaceState(null, "", "#/" + entry[0]); }
  const holder = h("div", null, skeleton());
  app.replaceChildren(shell(holder, entry[0]));
  try {
    const mod = await loaders[entry[3]]();
    const fn = mod[S.user.role + "_" + entry[0]] || mod[entry[0]] || mod.default;
    const node = await fn({ args, user: S.user, refresh: route });
    if (my !== token) return;
    holder.replaceChildren(node);
    if (S.user.role === "customer" && !askedLocation()) askLocation({ onDone: route });
    document.title = entry[1] + " · HomeMatch"; window.scrollTo(0, 0);
  } catch (e) {
    if (my !== token) return;
    holder.replaceChildren(empty("Could not load this page", e.message, h("button", { class: "btn", onClick: route }, "Try again")));
  }
}
boot();
