import { S } from "./state.js";
import { t } from "./i18n.js";
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "class") el.className = v;
    else if (k === "value" || k === "checked" || k === "disabled" || k === "selected") el[k] = v;
    else el.setAttribute(k, v === true ? "" : (k === "placeholder" || k === "aria-label" || k === "title") ? t(String(v)) : v);
  }
  const add = (c) => {
    if (c == null || c === false) return;
    if (Array.isArray(c)) c.forEach(add);
    else el.append(c.nodeType ? c : document.createTextNode(t(String(c))));
  };
  kids.forEach(add);
  return el;
}

const P = {
  home: "M3 11 12 3l9 8v10h-6v-6H9v6H3z", search: "M10 3a7 7 0 1 0 4.2 12.6l5.1 5.1 1.4-1.4-5.1-5.1A7 7 0 0 0 10 3zm0 2a5 5 0 1 1 0 10 5 5 0 0 1 0-10z",
  cal: "M7 2v2H4v18h16V4h-3V2h-2v2H9V2zM6 9h12v11H6z", chat: "M3 4h18v13H8l-5 4z", wallet: "M3 6h16v3h2v10H3zm2 3v8h14v-4h-4v-2h4V8H5z",
  help: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm-1 15v-2h2v2zm3-6c-1 1-2 1.3-2 3h-2c0-2.5 1.4-3 2.2-3.8.6-.7.4-1.7-.7-1.7-.8 0-1.5.5-1.5 1.5H8c0-2 1.6-3.5 3.8-3.5 3 0 4.200 2.700 2.200 4.500z",
  user: "M12 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zm0 2c-5 0-9 2.500-9 6v2h18v-2c0-3.500-4-6-9-6z", bell: "M12 22a2.500 2.500 0 0 0 2.500-2.500h-5A2.500 2.500 0 0 0 12 22zm7-6V11a7 7 0 0 0-5-6.700V3a2 2 0 0 0-4 0v1.300A7 7 0 0 0 5 11v5l-2 2v1h18v-1z",
  moon: "M20 14.500A8 8 0 0 1 9.500 4 8.500 8.500 0 1 0 20 14.500z", heart: "M12 21s-8-5.200-8-11a4.500 4.500 0 0 1 8-2.800A4.500 4.500 0 0 1 20 10c0 5.800-8 11-8 11z",
  star: "m12 2 3 6.500 7 .8-5.200 4.800 1.500 7L12 17.500 5.700 21l1.500-7L2 9.300l7-.8z", check: "M9 16.200 4.800 12l-1.400 1.400L9 19 21 7l-1.400-1.400z",
  shield: "M12 2 4 5v6c0 5 3.400 9.500 8 11 4.600-1.500 8-6 8-11V5z", pin: "M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7zm0 9.500A2.500 2.500 0 1 1 12 6a2.500 2.500 0 0 1 0 5.500z",
  out: "M10 3H4v18h6v-2H6V5h4zm6 4-1.400 1.400L17.200 11H9v2h8.200l-2.600 2.600L16 17l5-5z", plus: "M11 5h2v6h6v2h-6v6h-2v-6H5v-2h6z", grid: "M3 3h8v8H3zm10 0h8v8h-8zM3 13h8v8H3zm10 0h8v8h-8z",
  users: "M16 11a4 4 0 1 0-4-4 4 4 0 0 0 4 4zM8 12a3.500 3.500 0 1 0-3.500-3.500A3.500 3.500 0 0 0 8 12zm8 2c-3 0-8 1.500-8 4v2h16v-2c0-2.500-5-4-8-4zM8 14c-.3 0-.6 0-1 .1C5 14.500 1 15.700 1 18v2h5v-2c0-1.500.8-2.800 2-3.800z",
  spark: "M12 2l2.500 7.500L22 12l-7.500 2.500L12 22l-2.500-7.500L2 12l7.500-2.500z", clock: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm1 5v5.400l4 2.400-.800 1.300L11 13V7z",
  lock: "M17 9V7a5 5 0 0 0-10 0v2H5v13h14V9zm-8-2a3 3 0 0 1 6 0v2H9z", map: "M9 3 3 5v16l6-2 6 2 6-2V3l-6 2zm0 2.200 6 2v11.600l-6-2z", list: "M4 6h16v2H4zm0 5h16v2H4zm0 5h16v2H4z",
  filter: "M3 5h18l-7 8v6l-4-2v-4z", arrow: "M5 11h11.200l-4.600-4.600L13 5l7 7-7 7-1.400-1.400 4.600-4.600H5z", rupee: "M7 4h11v2h-3.200c.7.700 1.100 1.600 1.200 2.600H18v2h-2c-.4 2.600-2.300 4-5.200 4H9.600L16 21h-3L7 14v-2h3.800c1.700 0 2.800-.8 3.100-2H7V8h6.700C13.300 6.800 12.400 6 10.800 6H7z",
  ticket: "M3 7h18v4a2 2 0 0 0 0 4v4H3v-4a2 2 0 0 0 0-4z", send: "M2 21 23 12 2 3v7l15 2-15 2z", x: "M6 6l12 12M18 6 6 18",
};
export function icon(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", P[name] || P.help);
  if (name === "x") { p.setAttribute("fill", "none"); p.setAttribute("stroke", "currentColor"); p.setAttribute("stroke-width", "2"); }
  else p.setAttribute("fill", "currentColor");
  s.append(p); return s;
}

export const brandGlyph = () => {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 32 32"); s.setAttribute("aria-hidden", "true");
  s.innerHTML = '<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#8b5a36"/><stop offset="1" stop-color="#b98052"/></linearGradient></defs><rect width="32" height="32" rx="9" fill="url(#bg)"/><path d="M7 16 16 8l9 8v9h-6v-6h-6v6H7z" fill="#fff"/><path d="M16 15.200c-1.400-1.600-3.600-.300-2.600 1.400.5.900 2.600 2.300 2.600 2.300s2.100-1.400 2.600-2.300c1-1.700-1.200-3-2.600-1.400z" fill="#8b5a36"/>';
  return s;
};

export const money = (n) => "₹" + Number(n || 0).toLocaleString("en-IN");
export const cap = (s) => (s || "").charAt(0).toUpperCase() + (s || "").slice(1);
export function ago(iso) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now"; if (s < 3600) return Math.floor(s / 60) + " min ago";
  if (s < 86400) return Math.floor(s / 3600) + " h ago"; return Math.floor(s / 86400) + " d ago";
}
export const initials = (n) => (n || "?").split(" ").map((x) => x[0]).slice(0, 2).join("").toUpperCase();
export const stars = (r) => (r ? "★ " + Number(r).toFixed(1) : "New");
export const SKILL_ICON = { maid: "🧹", cook: "🍳", cleaner: "🧽", babysitter: "🧸", driver: "🚗" };
const STATUS = { requested: ["Waiting for reply", "warn"], countered: ["Counter offer", "info"], accepted: ["Accepted · pay to confirm", "info"],
  active: ["Active", "ok"], completed: ["Completed", "ok"], declined: ["Declined", "bad"], cancelled: ["Cancelled", "bad"], disputed: ["Under review", "bad"] };
export const statusBadge = (s) => h("span", { class: "badge " + (STATUS[s]?.[1] || "") }, STATUS[s]?.[0] || s);

export function toast(msg, err = false) {
  let box = document.querySelector(".toasts");
  if (!box) { box = h("div", { class: "toasts", role: "status", "aria-live": "polite" }); document.body.append(box); }
  const t = h("div", { class: "toast" + (err ? " err" : "") }, msg);
  box.append(t); setTimeout(() => t.remove(), 3800);
}

/** modal(title, bodyNode, [{label, cls, run: async (close)=>{}}], {drawer}) */
export function modal(title, body, actions = [], opts = {}) {
  const d = h("dialog", { class: opts.drawer ? "drawer" : opts.wide ? "wide" : opts.auth ? "auth" : "", "aria-label": title || "Dialog" });
  const close = () => { d.close(); d.remove(); };
  const foot = h("div", { class: "row", style: "justify-content:flex-end" }, actions.map((a) => {
    const b = h("button", { class: "btn " + (a.cls || ""), type: "button", onClick: async () => {
      b.disabled = true;
      try { const keep = await a.run?.(close); if (keep !== false) close(); } catch (e) { toast(e.message, true); }
      b.disabled = false;
    } }, a.label);
    return b;
  }));
  d.append(h("div", { class: "dlg" },
    h("header", null, h("h2", { style: "margin:0" }, title), h("button", { class: "ib", "aria-label": "Close", onClick: close }, icon("x"))),
    body, actions.length ? foot : null));
  d.addEventListener("cancel", () => setTimeout(() => d.remove()));
  document.body.append(d); d.showModal();
  return { close, el: d };
}

export function field(label, input) { return h("label", null, label, input); }
export function select(opts, value, props = {}) {
  return h("select", props, opts.map((o) => { const [v, t] = Array.isArray(o) ? o : [o, cap(o)]; return h("option", { value: v, selected: v === value }, t); }));
}
export function empty(title, text, action) { return h("div", { class: "empty" }, h("b", null, title), text, action ? h("div", { style: "margin-top:1rem" }, action) : null); }
export function figure(v, label, ic, tone = "pink") {
  return h("div", { class: "card stat" }, ic ? h("div", { class: "ico " + tone }, ic.length > 2 ? icon(ic) : ic) : null,
    h("div", { class: "figure" }, v, h("small", { class: "muted" }, label)));
}
const GRAD = [["#a0693f", "#c99467"], ["#8b5a36", "#b98052"], ["#7a4c2c", "#a8703f"], ["#a8703f", "#d79a6b"], ["#96623a", "#c9966f"], ["#5a3219", "#8b5a36"]];
export function avatar(name, id = 0, cls = "") {
  const g = GRAD[Math.abs(Number(id) || 0) % GRAD.length];
  return h("div", { class: "avatar " + cls, style: `--a1:${g[0]};--a2:${g[1]}`, "aria-hidden": "true" }, initials(name));
}
export function greeting() { const hr = new Date().getHours(); return hr < 12 ? "Good morning" : hr < 17 ? "Good afternoon" : "Good evening"; }
export const SKILL_TINT = { maid: "#f6ebe0", cook: "#fff0d1", cleaner: "#f6ebe0", babysitter: "#fbf4ec", driver: "#f6e6d6" };
export const SKILL_NAME = { maid: "Maid", cook: "Cook", cleaner: "Cleaner", babysitter: "Babysitter", driver: "Driver" };
export const SKILL_SUB = { maid: "Home cleaning and housework", cook: "Daily meals and kitchen help", cleaner: "Deep cleaning services", babysitter: "Child care and school help", driver: "Safe city driving" };
export function bar(pct, cls = "") { return h("div", { class: "bar " + cls }, h("i", { style: `width:${Math.max(2, Math.min(100, pct))}%` })); }
export const skeleton = (n = 3) => h("div", { class: "grid g3" }, Array.from({ length: n }, () => h("div", { class: "skel" })));

/** Card that leans toward the cursor and follows it a little, with a soft spotlight. Off for touch / reduced motion. */
export function tilt(el, { max = 9, shift = 14 } = {}) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || matchMedia("(pointer: coarse)").matches) return el;
  el.classList.add("tilt");
  let raf = 0;
  el.addEventListener("pointermove", (e) => {
    const r = el.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => {
      el.classList.add("live");
      el.style.setProperty("--ry", `${(x - .5) * 2 * max}deg`);
      el.style.setProperty("--rx", `${-(y - .5) * 2 * max}deg`);
      el.style.setProperty("--tx", `${(x - .5) * 2 * shift}px`);
      el.style.setProperty("--ty", `${(y - .5) * 2 * shift}px`);
      el.style.setProperty("--mx", `${x * 100}%`);
      el.style.setProperty("--my", `${y * 100}%`);
    });
  });
  el.addEventListener("pointerleave", () => {
    cancelAnimationFrame(raf);
    el.classList.remove("live");
    ["--rx", "--ry", "--tx", "--ty"].forEach((k) => el.style.setProperty(k, "0"));
  });
  return el;
}

const COMMON_PW = new Set(["password", "password1", "password@123", "passw0rd", "qwerty123", "12345678", "123456789", "1234567890",
  "iloveyou", "admin123", "welcome1", "letmein1", "homematch", "homematch1", "abc12345", "india123"]);
const PW_TESTS = {
  length: (p) => p.length >= 8 && p.length <= 128, upper: (p) => /[A-Z]/.test(p), lower: (p) => /[a-z]/.test(p),
  digit: (p) => /\d/.test(p), special: (p) => /[^A-Za-z0-9\s]/.test(p),
  personal: (p, email) => { const l = (email || "").split("@")[0].toLowerCase(); return !(COMMON_PW.has(p.toLowerCase()) || (l.length >= 4 && p.toLowerCase().includes(l))); },
};
/** Live "password rules" checklist under a password input. The server enforces the same rules. */
export function passwordRules(input, getEmail = () => "") {
  const rules = (S.meta && S.meta.password_rules) || [];
  const items = rules.map((r) => h("li", { "data-rule": r.id }, h("span", { class: "tick", "aria-hidden": "true" }, "○"), r.label));
  const el = h("ul", { class: "pwrules", "aria-label": "Password rules", "aria-live": "polite" }, items);
  const check = () => {
    const p = input.value;
    let all = true;
    items.forEach((li) => {
      const ok = p.length > 0 && PW_TESTS[li.dataset.rule](p, getEmail());
      li.classList.toggle("ok", ok);
      li.firstChild.textContent = ok ? "✓" : "○";
      all = all && ok;
    });
    return all;
  };
  input.addEventListener("input", check);
  check();
  return { el, ok: check };
}
