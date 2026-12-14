import { h, field, select, modal, toast } from "./ui.js";
import { get, patch } from "./api.js";
import { S } from "./state.js";

/** Asks where the family is looking for help. Shown once per login and from the location chip in the header. */
export function askLocation({ onDone, force = false } = {}) {
  const u = S.user, M = S.meta;
  const city = select(Object.keys(M.areas), u.city), area = select(M.areas[u.city], u.area);
  const soc = h("input", { value: u.society || "", maxlength: 80, placeholder: "e.g. Skyline Heights (optional)", list: "loc-soc" }), dl = h("datalist", { id: "loc-soc" });
  const loadSoc = () => get(`/societies?city=${encodeURIComponent(city.value)}&area=${encodeURIComponent(area.value)}`).then((r) => dl.replaceChildren(...r.items.map((s) => h("option", { value: s })))).catch(() => {});
  city.addEventListener("change", () => { area.replaceChildren(...M.areas[city.value].map((a) => h("option", { value: a }, a))); loadSoc(); });
  area.addEventListener("change", loadSoc); loadSoc();
  try { sessionStorage.setItem("hm-loc", "1"); } catch { /* ignore */ }
  modal("Where do you need help?", h("div", { class: "stack" },
    h("p", { class: "muted", style: "margin:0" }, "Choose the city and area you are looking in. Workers from your own apartment are shown first."),
    h("div", { class: "fields" }, field("City", city), field("Area", area)), field("Apartment or society", soc), dl),
    [{ label: force ? "Update location" : "Continue", cls: "gold", run: async () => {
      const r = await patch("/me", { city: city.value, area: area.value, society: soc.value });
      S.user = r.user; try { sessionStorage.setItem("hm-find", JSON.stringify({ ...JSON.parse(sessionStorage.getItem("hm-find") || "{}"), city: r.user.city, area: "" })); } catch { /* ignore */ }
      toast(`Looking in ${r.user.area}, ${r.user.city}`); onDone?.();
    } }]);
}
export const askedLocation = () => { try { return sessionStorage.getItem("hm-loc") === "1"; } catch { return true; } };
