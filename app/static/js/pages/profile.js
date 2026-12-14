import { h, field, select, money, toast, cap, bar , passwordRules } from "../ui.js";
import { get, post, patch } from "../api.js";
import { S } from "../state.js";

import { workerDetails } from "./mydetails.js";

export async function profile({ user, refresh }) {
  if (user.role === "worker") return workerDetails({ user, refresh });
  const me = (await get("/auth/me")).user, p = me.profile;
  const name = h("input", { value: me.name }), phone = h("input", { type: "tel", value: me.phone || "" });
  const society = h("input", { value: me.society || "", maxlength: 80, placeholder: "e.g. Skyline Heights" });
  const city = select(Object.keys(S.meta.areas), me.city), area = select(S.meta.areas[me.city], me.area);
  city.addEventListener("change", () => area.replaceChildren(...S.meta.areas[city.value].map((a) => h("option", { value: a }, a))));
  const wf = p ? { bio: h("textarea", { value: p.bio, maxlength: 300 }), sal: h("input", { type: "number", min: 1000, step: 100, value: p.expected_salary }),
    exp: h("input", { type: "number", min: 0, max: 40, value: p.experience }), shift: select(S.meta.shifts, p.shift), lang: h("input", { value: p.languages }) } : null;
  if (wf) wf.bio.value = p.bio;
  const old = h("input", { type: "password", autocomplete: "current-password" }), nw = h("input", { type: "password", autocomplete: "new-password" });
  const pwRules = passwordRules(nw, () => me.email);
  const save = async () => {
    try {
      await patch("/me", { name: name.value, phone: phone.value, city: city.value, area: area.value, society: society.value });
      if (wf) await patch("/worker/profile", { bio: wf.bio.value, expected_salary: wf.sal.value, experience: wf.exp.value, shift: wf.shift.value, languages: wf.lang.value });
      toast("Saved"); S.user = (await get("/auth/me")).user; refresh();
    } catch (e) { toast(e.message, true); }
  };
  return h("div", { class: "stack" }, h("h1", { class: "page-title" }, "Profile"),
    h("div", { class: "grid g2" },
      h("section", { class: "card stack" }, h("h2", null, "About you"), field("Name", name), field("Phone (shown only when a booking is active)", phone),
        h("div", { class: "fields" }, field("City", city), field("Area", area)), field("Apartment / society (so workers in your building can find you)", society),
        h("small", { class: "muted" }, `Your HomeMatch ID: ${me.hm_id}`),
        wf ? [field("Short bio", wf.bio), h("div", { class: "fields" }, field("Expected salary / month", wf.sal), field("Experience (years)", wf.exp), field("Shift", wf.shift)), field("Languages", wf.lang)] : null,
        h("button", { class: "btn gold", onClick: save }, "Save changes")),
      h("section", { class: "card stack" }, h("h2", null, "Change password"), field("Current password", old), field("New password", nw), pwRules.el,
        h("button", { class: "btn", onClick: async () => { try { await post("/me/password", { old: old.value, new: nw.value }); toast("Password changed. Other devices were signed out."); old.value = nw.value = ""; pwRules.ok(); } catch (e) { toast(e.message, true); } } }, "Update password"),
        p ? h("p", { class: "muted" }, "Verification: ", h("span", { class: "badge " + (p.verified === "verified" ? "ok" : "warn") }, p.verified === "verified" ? "✔ verified" : p.verified)) : null)));
}
