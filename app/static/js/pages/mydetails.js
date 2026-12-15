import { h, field, select, toast, cap, bar, modal, SKILL_NAME } from "../ui.js";
import { get, post, patch } from "../api.js";
import { S } from "../state.js";

/** A row of toggle chips. `opts` is {key: label}; get() returns the chosen keys. */
export function multi(opts, chosen = [], { max } = {}) {
  const sel = new Set(chosen), box = h("div", { class: "chips", role: "group" });
  const draw = () => box.replaceChildren(...Object.entries(opts).map(([k, l]) => h("button", { type: "button", class: "chip", "aria-pressed": sel.has(k), onClick: () => {
    if (sel.has(k)) sel.delete(k); else if (!max || sel.size < max) sel.add(k); else return;
    draw(); box.dispatchEvent(new Event("change")); } }, l)));
  draw();
  return { el: box, get: () => [...sel] };
}
const yesno = (value, onChange) => { const box = h("div", { class: "seg", role: "group" }); let v = !!value;
  const draw = () => box.replaceChildren(h("button", { type: "button", "aria-pressed": v, onClick: () => { v = true; draw(); onChange?.(v); } }, "Yes"), h("button", { type: "button", "aria-pressed": !v, onClick: () => { v = false; draw(); onChange?.(v); } }, "No"));
  draw(); return { el: box, get: () => v }; };
const section = (title, hint, ...kids) => h("section", { class: "card stack" }, h("div", null, h("h2", { style: "margin:0" }, title), hint ? h("small", { class: "muted" }, hint) : null), ...kids);

export async function workerDetails({ user, refresh }) {
  const me = (await get("/auth/me")).user, p = me.profile, M = S.meta;
  const name = h("input", { value: me.name }), phone = h("input", { type: "tel", value: me.phone || "", inputmode: "tel" });
  const dob = h("input", { type: "date", value: p.dob || "", max: new Date(Date.now() - 18 * 365.25 * 864e5).toISOString().slice(0, 10) });
  const jobType = select(Object.entries(M.job_types), p.job_type), skill = select(M.skills.map((s) => [s, SKILL_NAME[s]]), p.skill);
  const city = select(Object.keys(M.areas), me.city), area = select(M.areas[me.city], me.area);
  const addr = h("input", { value: p.address || "", maxlength: 200, placeholder: "House / flat number, street" });
  const soc = h("input", { value: me.society || "", maxlength: 80, placeholder: "e.g. Skyline Heights", list: "soc-list" }), dl = h("datalist", { id: "soc-list" });
  const loadSoc = () => get(`/societies?city=${encodeURIComponent(city.value)}&area=${encodeURIComponent(area.value)}`).then((r) => dl.replaceChildren(...r.items.map((s) => h("option", { value: s })))).catch(() => {});
  const areasBox = h("div"); let areasPick;
  const drawAreas = () => { areasPick = multi(Object.fromEntries(M.areas[city.value].map((a) => [a, a])), (city.value === me.city ? p.work_areas : [])); areasBox.replaceChildren(areasPick.el); };
  city.addEventListener("change", () => { area.replaceChildren(...M.areas[city.value].map((a) => h("option", { value: a }, a))); drawAreas(); loadSoc(); });
  area.addEventListener("change", loadSoc); drawAreas(); loadSoc();
  const upi = h("input", { value: p.upi_id || "", maxlength: 60, placeholder: "name@bank", autocomplete: "off" });
  const km = h("input", { type: "range", min: 1, max: 30, value: p.max_km }), kmL = h("b", null, `${p.max_km} km`);
  km.addEventListener("input", () => { kmL.textContent = km.value + " km"; });
  const cur = h("input", { type: "number", min: 0, step: 500, value: p.current_salary || "", placeholder: "What you earn now (optional)" });
  const exp = h("input", { type: "number", min: 0, max: 40, value: p.experience }), sal = h("input", { type: "number", min: 1000, step: 100, value: p.expected_salary });
  const shift = select(M.shifts, p.shift), lang = h("input", { value: p.languages }), bio = h("textarea", { maxlength: 300 }); bio.value = p.bio;
  const extra = multi(Object.fromEntries((M.skill_extra[p.skill] || []).concat(p.skills_extra.filter((x) => !(M.skill_extra[p.skill] || []).includes(x))).map((x) => [x, x])), p.skills_extra);
  const same = yesno(p.prev_same_society, (v) => { prevBox.hidden = !v; });
  const left = select([["", "Choose"], ...Object.entries(M.left_reasons)], p.left_reason), issue = yesno(p.left_issue, (v) => { issueNote.hidden = !v; });
  const issueNote = h("textarea", { maxlength: 200, placeholder: "Tell us briefly what happened (only our team sees this)" }); issueNote.value = p.left_note; issueNote.hidden = !p.left_issue;
  const prevBox = h("div", { class: "stack", hidden: !p.prev_same_society }, field("Why did you leave your earlier work?", left), h("div", null, h("span", { class: "lbl" }, "Was there any issue?"), issue.el), issueNote);
  const limits = multi(M.limits, p.limits);
  const houses = h("input", { type: "number", min: 0, max: 30, value: p.houses_in_society }), maxh = h("input", { type: "number", min: 1, max: 30, value: p.max_houses_day });
  const more = yesno(p.open_to_more);
  const docs = multi(M.doc_kinds, p.docs), share = yesno(p.resume_public);
  const age = p.age != null ? `${p.age} years old` : "Add your date of birth";
  const done = [phone.value, dob.value, addr.value, soc.value, p.work_areas.length, bio.value.length > 15].filter(Boolean).length;
  const save = async () => {
    try {
      await patch("/me", { name: name.value, phone: phone.value, dob: dob.value || undefined, city: city.value, area: area.value, society: soc.value, address: addr.value });
      await patch("/worker/profile", { skill: skill.value, job_type: jobType.value, work_areas: areasPick.get(), max_km: km.value, current_salary: cur.value || 0, upi_id: upi.value, expected_salary: sal.value,
        experience: exp.value, shift: shift.value, languages: lang.value, bio: bio.value, skills_extra: extra.get(), prev_same_society: same.get(), left_reason: same.get() ? left.value : "",
        left_issue: same.get() && issue.get(), left_note: same.get() && issue.get() ? issueNote.value : "", limits: limits.get(), houses_in_society: houses.value, max_houses_day: maxh.value,
        open_to_more: more.get(), docs: docs.get(), resume_public: share.get() });
      toast("Saved"); S.user = (await get("/auth/me")).user; refresh();
    } catch (e) { toast(e.message, true); }
  };
  return h("div", { class: "stack" },
    h("div", { class: "row sp" }, h("div", null, h("h1", { class: "page-title", style: "margin:0" }, "My details"), h("p", { class: "muted", style: "margin:.2rem 0 0" }, `Your HomeMatch ID: ${me.hm_id} · ${age}`)),
      h("button", { class: "btn gold", onClick: save }, "Save all")),
    done < 6 ? h("div", { class: "card flat" }, h("b", null, `Profile ${Math.round(done / 6 * 100)}% complete`), bar(done / 6 * 100, "pinkbar"), h("small", { class: "muted" }, "Families see complete profiles first. Everything marked optional can be skipped.")) : null,
    section("Basic information", "", h("div", { class: "fields" }, field("Full name", name), field("Mobile number", phone), field("Date of birth", dob)),
      h("div", { class: "fields" }, field("Job type", jobType), field("Job category", skill), field("Shift", shift)),
      h("div", { class: "fields" }, field("City", city), field("Area", area)), field("Address", addr), field("Apartment / society name", soc), dl),
    section("Where and how far you will work", "We show you to families inside these areas and this distance first.",
      h("div", null, h("span", { class: "lbl" }, "Areas you are willing to work in (leave empty for anywhere in the city)"), areasBox),
      h("div", null, h("span", { class: "lbl" }, "How far will you travel? ", kmL), km),
      h("div", { class: "fields" }, field("Salary you expect (₹ / month)", sal), field("Your current salary (₹ / month, private)", cur), field("Experience (years)", exp))),
    section("Salary payout", "Your monthly salary is paid to this UPI ID after the family confirms the work. Only our team sees it.", field("UPI ID", upi)),
    section("Skills", "Pick what you are good at.", extra.el, field("Languages you speak", lang), field("About you", bio)),
    section("Earlier work", "Private. Only you and our review team can see this.",
      h("div", null, h("span", { class: "lbl" }, "Did you work in the same apartment earlier?"), same.el), prevBox),
    section("Health and work limits (optional)", "Tell us only what you want to share. We use it to avoid sending you work that does not suit you. We never show a diagnosis.",
      limits.el),
    section("Homes in your apartment", "So we can tell you when more families in the same building need help.",
      h("div", { class: "fields" }, field("Homes you work in now in this apartment", houses), field("Most homes you can do in one day", maxh)),
      h("div", null, h("span", { class: "lbl" }, "Are you open to more homes in the same apartment?"), more.el)),
    section("Documents", "Tick the documents you can show. Our team asks for the copy during verification.", docs.el,
      p.verified === "verified" ? h("span", { class: "badge ok" }, "✔ ID verified") : h("button", { class: "btn ghost sm", onClick: async () => { await post("/worker/verification"); toast("Sent to our team for review"); refresh(); } }, "Request ID verification")),
    section("Resume (optional)", "A one-page summary families can read and print.",
      h("div", null, h("span", { class: "lbl" }, "Share my resume with families on my profile"), share.el),
      h("button", { class: "btn ghost sm", onClick: () => viewResume(me.id) }, "Preview my resume")),
    h("div", { class: "row", style: "justify-content:flex-end" }, h("button", { class: "btn gold", onClick: save }, "Save all")));
}

export async function viewResume(id) {
  const r = (await get(`/workers/${id}/resume`)).resume;
  const row = (k, v) => v ? h("div", { class: "row sp", style: "border-bottom:1px solid var(--line);padding:.4rem 0" }, h("span", { class: "muted" }, k), h("b", null, v)) : null;
  modal("Resume", h("div", { class: "resume stack" },
    h("h2", { style: "margin:0" }, r.name), h("p", { class: "muted", style: "margin:0" }, `${SKILL_NAME[r.skill]} · ${r.job_type} · ID ${r.hm_id}${r.verified ? " · ✔ ID verified" : ""}`),
    h("p", null, r.bio || ""), row("Age", r.age ? r.age + " years" : ""), row("Experience", `${r.experience} years`), row("Languages", r.languages), row("Shift", cap(r.shift)),
    row("Lives in", `${r.area}, ${r.city}`), row("Apartment", r.society), row("Works in", r.work_areas.join(", ")), row("Rating", r.rating ? `${r.rating.toFixed(1)} / 5 from ${r.reviews} reviews` : "New on HomeMatch"),
    row("Jobs on HomeMatch", r.jobs_done), row("Documents ready", r.docs.join(", ")), row("Expected salary", "₹" + r.expected_salary.toLocaleString("en-IN") + " / month"), row("Member since", r.member_since),
    r.skills.length ? h("div", null, h("small", { class: "muted" }, "Skills"), h("div", { class: "chips", style: "margin-top:.4rem" }, r.skills.map((x) => h("span", { class: "tag" }, x)))) : null),
    [{ label: "Print or save as PDF", cls: "gold", run: () => { window.print(); return false; } }]);
}
