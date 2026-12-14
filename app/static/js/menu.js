import { h, icon, avatar, modal } from "./ui.js";
import { post } from "./api.js";
import { S } from "./state.js";
import { LANGS, getLang, setLang } from "./i18n.js";

/** The little menu that opens from "Profile": language, log out, help. */
export function openMenu(anchor, { onChange }) {
  document.querySelector(".pmenu")?.remove();
  const u = S.user, cur = LANGS.find((l) => l[0] === getLang()) || LANGS[0];
  const close = () => { m.remove(); document.removeEventListener("click", away, true); document.removeEventListener("keydown", esc); };
  const away = (e) => { if (!m.contains(e.target) && !anchor.contains(e.target)) close(); };
  const esc = (e) => { if (e.key === "Escape") close(); };
  let pick = () => {};
  const chooseLanguage = () => {
    close();
    const grid = h("div", { class: "langs", role: "radiogroup", "aria-label": "Choose your language" }, LANGS.map(([code, native, english]) => h("button", { type: "button", class: "lang", role: "radio", "aria-checked": code === getLang(),
      onClick: () => pick(code) }, h("b", null, native), h("small", null, english), code === getLang() ? h("span", { class: "tick", "aria-hidden": "true" }, "✓") : null)));
    const dlg = modal("Choose your language", grid, [], {});
    pick = (code) => { setLang(code); dlg.close(); onChange(); };
  };
  const row = (ic, label, extra, props) => h(props.href ? "a" : "button", { class: "prow", type: props.href ? null : "button", ...props }, h("span", { class: "pic" }, icon(ic)), h("span", { class: "plab" }, label), extra ? h("small", null, extra) : null);
  const m = h("div", { class: "pmenu", role: "menu", "aria-label": "Profile menu" },
    h("a", { class: "phead", href: "#/profile", onClick: close }, avatar(u.name, u.id), h("span", null, h("b", null, u.name), h("small", null, "View profile"))),
    row("spark", "Language", cur[1], { onClick: chooseLanguage }),
    row("out", "Log out", "", { onClick: async () => { close(); await post("/auth/logout"); S.user = null; try { sessionStorage.removeItem("hm-loc"); } catch { /* ignore */ } location.hash = ""; onChange(); } }),
    row("help", "Help", "", { href: "#/support", onClick: close }));
  const host = anchor.closest("header"); if (!host) m.classList.add("low");
  (host || document.body).append(m);
  setTimeout(() => { document.addEventListener("click", away, true); document.addEventListener("keydown", esc); }, 0);
}
