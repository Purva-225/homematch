import { h, field, modal, money, toast, SKILL_ICON, SKILL_NAME } from "../ui.js";
import { post } from "../api.js";
import { S } from "../state.js";
import { multi } from "./mydetails.js";

const HIRE_INFO = {
  full: ["Full time", "Works most of the day, every day. Best for a regular helper.", "🏠"],
  half: ["Half day", "A morning or an evening shift. Best for cooking, cleaning or school hours.", "⏰"],
  ondemand: ["On demand", "A few hours when you need, or a one-time job.", "⚡"],
};
const RANGES = [["Under ₹6,000", 0, 6000], ["₹6,000 – 9,000", 6000, 9000], ["₹9,000 – 12,000", 9000, 12000], ["₹12,000 and above", 12000, 0]];

/** Asks what kind of hiring the family wants, for how long, any work limits that matter, and the price range. */
export function hireWizard(skill, { onGo }) {
  let type = "full", hours = 8, shift = "";
  const cards = h("div", { class: "optcards", role: "radiogroup", "aria-label": "How do you want to hire?" }), hoursBox = h("div", { class: "chips", role: "group", "aria-label": "Hours per day" });
  const shiftSel = h("div", { class: "chips", role: "group", "aria-label": "Time of day" });
  const needs = multi(S.meta.needs);
  const lo = h("input", { type: "number", min: 0, step: 500, placeholder: "Minimum", "aria-label": "Lowest monthly salary" }), hi = h("input", { type: "number", min: 0, step: 500, placeholder: "Maximum", "aria-label": "Highest monthly salary" });
  const rangeBox = h("div", { class: "chips" });
  const draw = () => {
    cards.replaceChildren(...Object.entries(HIRE_INFO).map(([k, [t, d, e]]) => h("button", { type: "button", class: "opt", role: "radio", "aria-checked": type === k, "aria-pressed": type === k,
      onClick: () => { type = k; hours = k === "full" ? 8 : k === "half" ? 4 : 2; draw(); } }, h("i", null, e), h("b", null, t), h("small", null, d))));
    hoursBox.replaceChildren(...S.meta.hire_hours.map((n) => h("button", { type: "button", class: "chip", "aria-pressed": hours === n, onClick: () => { hours = n; draw(); } }, n + " hrs")));
    shiftSel.replaceChildren(...[["", "Any time"], ["morning", "Morning"], ["evening", "Evening"], ["fullday", "Full day"]].map(([v, l]) => h("button", { type: "button", class: "chip", "aria-pressed": shift === v, onClick: () => { shift = v; draw(); } }, l)));
    rangeBox.replaceChildren(...RANGES.map(([l, a, b]) => h("button", { type: "button", class: "chip", "aria-pressed": Number(lo.value || 0) === a && Number(hi.value || 0) === b, onClick: () => { lo.value = a || ""; hi.value = b || ""; draw(); } }, l)));
  };
  lo.addEventListener("input", draw); hi.addEventListener("input", draw); draw();
  const state = () => ({ skill, hire: type, hours, shift, needs: needs.get(), min_salary: Number(lo.value) || 0, max_salary: Number(hi.value) || 0 });
  const body = h("div", { class: "stack" },
    h("div", null, h("span", { class: "lbl" }, "How do you want to hire?"), cards),
    h("div", { class: "fields" }, h("div", null, h("span", { class: "lbl" }, "Hours per day"), hoursBox), h("div", null, h("span", { class: "lbl" }, "Time of day"), shiftSel)),
    h("div", null, h("span", { class: "lbl" }, "Does the work include any of these? (we will not suggest workers who avoid them)"), needs.el),
    h("div", null, h("span", { class: "lbl" }, "Your price range per month"), rangeBox, h("div", { class: "fields", style: "margin-top:.5rem" }, field("From (₹)", lo), field("To (₹)", hi))));
  modal(`${SKILL_ICON[skill]} ${SKILL_NAME[skill]}: tell us a little more`, body, [
    { label: "Tell families in my apartment", cls: "ghost", run: async () => {
      const s = state();
      try { await post("/requirements", { skill, hire_type: s.hire, hours: s.hours, shift: s.shift, needs: s.needs, budget_min: s.min_salary, budget_max: s.max_salary }); toast("Posted. Workers who already work in your apartment will see it."); }
      catch (e) { toast(e.message, true); return false; }
      return false;
    } },
    { label: "Show workers", cls: "gold", run: () => onGo(state()) }], { wide: true });
}
