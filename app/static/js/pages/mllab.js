import { h, brandGlyph, select } from "../ui.js";
import { get } from "../api.js";

const rs = (n) => "₹" + Math.round(n).toLocaleString("en-IN");
const NS = "http://www.w3.org/2000/svg";
const svg = (tag, attrs = {}, ...kids) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); kids.forEach((c) => e.append(c)); return e; };
const SKILL = { maid: "Maid", cook: "Cook", cleaner: "Cleaner", babysitter: "Babysitter", driver: "Driver" };

/** Line chart from numeric x values. series: [{name, values, cls, dash}], vline: {x, label} */
function lineChart({ x, series, label, fmtY = rs, height = 250, xTicks = null, vline = null, xLabel = "", counts = false }) {
  const W = 640, H = height, m = { l: 66, r: 16, t: 14, b: 38 };
  const all = series.flatMap((s) => s.values);
  let lo = Math.min(...all), hi = Math.max(...all);
  if (counts) { lo = 0; hi = Math.ceil(hi / 4) * 4; } else { const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad; }
  const x0 = Math.min(...x), x1 = Math.max(...x);
  const sx = (v) => m.l + ((v - x0) / (x1 - x0 || 1)) * (W - m.l - m.r), sy = (v) => H - m.b - ((v - lo) / (hi - lo)) * (H - m.t - m.b);
  const g = svg("g");
  for (let i = 0; i <= 4; i++) {
    const v = lo + ((hi - lo) * i) / 4, y = sy(v);
    g.append(svg("line", { x1: m.l, x2: W - m.r, y1: y, y2: y, class: "grid" }), Object.assign(svg("text", { x: m.l - 8, y: y + 4, class: "tick", "text-anchor": "end" }), { textContent: fmtY(v) }));
  }
  (xTicks || x.filter((_, i) => i % Math.ceil(x.length / 8) === 0)).forEach((v) => g.append(Object.assign(svg("text", { x: sx(v), y: H - m.b + 18, class: "tick", "text-anchor": "middle" }), { textContent: v })));
  if (xLabel) g.append(Object.assign(svg("text", { x: (m.l + W - m.r) / 2, y: H - 4, class: "tick", "text-anchor": "middle" }), { textContent: xLabel }));
  if (vline) { g.append(svg("line", { x1: sx(vline.x), x2: sx(vline.x), y1: m.t, y2: H - m.b, class: "vline" }), Object.assign(svg("text", { x: sx(vline.x) + (sx(vline.x) > W * 0.7 ? -5 : 5), y: m.t + 12, class: "tick", "text-anchor": sx(vline.x) > W * 0.7 ? "end" : "start" }), { textContent: vline.label })); }
  series.forEach((s) => g.append(svg("polyline", { points: x.map((v, i) => `${sx(v).toFixed(1)},${sy(s.values[i]).toFixed(1)}`).join(" "), class: "ln " + (s.cls || ""), ...(s.dash ? { "stroke-dasharray": s.dash } : {}) })));
  const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "mlchart", role: "img", "aria-label": label }, g);
  const legend = h("ul", { class: "mllegend" }, series.map((s) => h("li", null, h("i", { class: "sw " + (s.cls || ""), style: s.dash ? "border-top-style:dashed" : "" }), s.name)));
  return h("figure", { class: "mlfig" }, chart, legend);
}

/** Horizontal bars. rows: [{label, value, text, note}] */
function bars(rows, max) {
  const top = max || Math.max(...rows.map((r) => Math.abs(r.value)), 1);
  return h("div", { class: "mlbars" }, rows.map((r) => h("div", { class: "mlbar" },
    h("span", { class: "mlbar-l" }, r.label), h("div", { class: "mlbar-t", "aria-hidden": "true" }, h("i", { class: r.cls || "", style: `width:${Math.max(2, (Math.abs(r.value) / top) * 100)}%` })),
    h("b", null, r.text ?? r.value), r.note ? h("small", { class: "muted" }, r.note) : null)));
}

const panel = (id, step, info, body, fact) => h("section", { class: "card stack mlpanel", id },
  h("div", { class: "row sp" }, h("div", null, h("span", { class: "badge pink" }, step), h("h2", { style: "margin:.45rem 0 0" }, info.name)), h("span", { class: "badge info" }, info.job)),
  h("p", { class: "muted" }, info.short), fact ? h("p", { class: "mlfact" }, fact) : null, body);

function leaderboard(rep) {
  const worst = Math.max(...rep.leaderboard.map((b) => b.test_rmse));
  return h("section", { class: "card stack", id: "board" },
    h("div", { class: "row sp" }, h("h2", { style: "margin:0" }, "Leaderboard: which model predicts pay best?"), h("span", { class: "badge ok" }, `Best: ${rep.leaderboard.find((b) => b.key === rep.champion).name}`)),
    h("p", { class: "muted" }, `Every model learns from ${rep.meta.train.toLocaleString("en-IN")} workers, is tuned with 5-fold cross-validation, and is then scored on ${rep.meta.test.toLocaleString("en-IN")} workers it has never seen. Lower error is better. Typical error is in rupees per month.`),
    h("div", { class: "tbl-wrap" }, h("table", { class: "arch-table mltable" },
      h("thead", null, h("tr", null, ["Model", "Its job", "Test error", "", "R²", "CV error (±)"].map((c) => h("th", null, c)))),
      h("tbody", null, rep.leaderboard.map((b) => h("tr", { class: b.key === rep.champion ? "win" : "" },
        h("th", { scope: "row" }, b.name, b.key === rep.champion ? h("span", { class: "badge ok", style: "margin-left:.4rem" }, "Chosen") : null, b.key === "linear" ? h("span", { class: "badge", style: "margin-left:.4rem" }, "Old model") : null),
        h("td", null, b.job), h("td", null, h("b", null, rs(b.test_rmse))),
        h("td", { class: "mlcell" }, h("div", { class: "mlbar-t", "aria-hidden": "true" }, h("i", { class: b.key === rep.champion ? "win" : b.key === "linear" ? "old" : "", style: `width:${(b.test_rmse / worst) * 100}%` }))),
        h("td", null, b.test_r2.toFixed(3)), h("td", null, `${rs(b.cv_rmse)} ± ${Math.round(b.cv_std)}`)))))),
    h("p", { class: "muted" }, "Test error is the headline. Cross-validation error (CV) is what the models were tuned on; if the two are close, the model is not just memorising."));
}

function lassoPanel(rep, info) {
  const L = rep.lasso, kept = L.variables.filter((v) => v.kept), drop = L.variables.filter((v) => !v.kept);
  const path = L.path.slice().sort((a, b) => b.lam - a.lam);
  const body = h("div", { class: "stack" },
    h("div", { class: "mlchips" }, L.variables.map((v) => h("span", { class: "badge " + (v.kept ? "ok" : "bad") }, (v.kept ? "✓ keep · " : "✕ drop · ") + v.label))),
    h("p", null, drop.length ? `Lasso removed ${drop.map((d) => d.label.toLowerCase()).join(" and ")}: they do not move pay, so the other models never see them.` : "Lasso kept every variable."),
    L.gb_all ? h("p", { class: "mlfact" }, `Proof it helps: Gradient Boosting with every feature has a test error of ${rs(L.gb_all)}. With only the kept features it is ${rs(L.gb_selected)}.`) : null,
    h("p", { class: "muted" }, `Jobs completed survived because it is almost a copy of experience (correlation ${rep.ridge.corr_exp_jobs}). Lasso cannot tell which of two near-identical features is the real driver. That is exactly the case Ridge handles next.`),
    lineChart({ x: path.map((p) => -Math.log10(p.lam)), series: [{ name: "Features still in the model", values: path.map((p) => p.nonzero), cls: "c1" }], label: "Number of non-zero coefficients as the Lasso penalty gets weaker",
      counts: true, xTicks: [], vline: { x: -Math.log10(L.lam), label: "chosen penalty" }, xLabel: "strong penalty  →  weak penalty", height: 210 }),
    h("details", null, h("summary", null, "Coefficients at the chosen penalty (₹ per unit)"),
      h("div", { class: "tbl-wrap" }, h("table", { class: "arch-table" }, h("thead", null, h("tr", null, ["Feature", "Effect", "Verdict"].map((c) => h("th", null, c)))),
        h("tbody", null, L.coefs.map((c) => h("tr", null, h("th", { scope: "row" }, c.feature), h("td", null, c.kept ? rs(c.coef) : "0"), h("td", null, c.kept ? "kept" : "dropped to exactly 0"))))))),
    h("p", { class: "muted" }, `Penalty chosen by the ${L.rule}.`));
  return panel("lasso", "Step 1", info, body, `Kept ${kept.length} of ${L.variables.length} variables.`);
}

function ridgePanel(rep, info) {
  const R = rep.ridge;
  const body = h("div", { class: "stack" },
    h("p", null, `Experience and jobs completed move together (correlation ${R.corr_exp_jobs}, variance inflation ${R.vif_experience}). With few workers, plain least squares cannot split credit between them, so its coefficients jump around. We re-fitted both methods ${R.boot} times, each on ${R.sample} random workers:`),
    h("div", { class: "tbl-wrap" }, h("table", { class: "arch-table" }, h("thead", null, h("tr", null, ["Feature", "Plain least squares: swing (std)", "Ridge: swing (std)", "Steadier by"].map((c) => h("th", null, c)))),
      h("tbody", null, R.stability.map((s) => h("tr", null, h("th", { scope: "row" }, s.label), h("td", null, `±${s.ols_std}`), h("td", null, `±${s.ridge_std}`), h("td", null, s.ols_std > s.ridge_std ? `${(s.ols_std / Math.max(s.ridge_std, 0.001)).toFixed(1)}×` : "-")))))),
    h("p", { class: "mlfact" }, `Cost of the extra stability: the average test error is ${rs(R.small_sample_rmse.ridge)} for Ridge versus ${rs(R.small_sample_rmse.ols)} for least squares (penalty ${R.boot_lam}, the strongest one that costs at most 1% accuracy).`),
    h("h3", null, "What each factor is worth (stable price drivers)"),
    h("ul", { class: "mldrivers" }, R.drivers.map((d) => h("li", null, h("span", null, d.label), h("b", { class: d.value < 0 ? "neg" : "pos" }, (d.value >= 0 ? "+" : "−") + rs(Math.abs(d.value)) + " / month")))),
    h("details", null, h("summary", null, "How the penalty strength trades stability for accuracy"),
      h("div", { class: "tbl-wrap" }, h("table", { class: "arch-table" }, h("thead", null, h("tr", null, ["Penalty", "Experience swing (std)", "Test error"].map((c) => h("th", null, c)))),
        h("tbody", null, R.tradeoff.map((t) => h("tr", { class: t.lam === R.boot_lam ? "win" : "" }, h("th", { scope: "row" }, t.lam), h("td", null, `±${t.exp_std}`), h("td", null, rs(t.rmse)))))))));
  return panel("ridge", "Step 2", info, body, "Ridge is the model that tells a worker or customer what each factor is worth, and those numbers stay put when new data arrives.");
}

function polyPanel(rep, info) {
  const P = rep.poly, c = P.curve;
  const body = h("div", { class: "stack" },
    h("p", null, `Pay rises quickly in the first years and then flattens. A straight line cannot bend, so it is too low at the start and too high later. Degree ${P.degree} polynomial (${P.terms} terms, with a Ridge penalty ${P.lam} to stop it from over-bending) follows the curve.`),
    lineChart({ x: c.x, series: [{ name: "Simulated true pay", values: c.truth, cls: "c0", dash: "6 4" }, { name: "Straight line (old)", values: c.linear, cls: "c3" }, { name: "Polynomial", values: c.poly, cls: "c1" }, { name: "Gradient Boosting", values: c.boost, cls: "c2" }],
      label: `Monthly pay by years of experience for a ${P.example}`, xLabel: `Years of experience (${P.example})` }),
    h("p", { class: "mlfact" }, `Product use: the "Your earning path" estimate, which shows a worker how pay grows with each extra year. Test error: polynomial ${rs(P.rmse_poly)} versus ${rs(rep.leaderboard[0].test_rmse)} for the straight-line baseline.`));
  return panel("poly", "Step 3", info, body, null);
}

function treePanel(rep, info) {
  const T = rep.tree;
  const body = h("div", { class: "stack" },
    h("p", null, `The tree is kept to ${T.depth} levels on purpose, so a person can read it. It ends in ${T.leaves} groups of similar workers. The biggest groups:`),
    h("div", { class: "tbl-wrap" }, h("table", { class: "arch-table" }, h("thead", null, h("tr", null, ["If the worker is…", "Typical pay", "Workers"].map((c) => h("th", null, c)))),
      h("tbody", null, T.rules.map((r) => h("tr", null, h("td", null, r.text.charAt(0).toUpperCase() + r.text.slice(1)), h("td", null, h("b", null, rs(r.value))), h("td", null, r.n)))))),
    h("p", { class: "mlfact" }, `Product use: the "Why this price?" box. Every estimate shows the rules that this exact worker followed. Test error ${rs(rep.leaderboard.find((b) => b.key === "tree").test_rmse)}: readable, but less exact than the forest and boosting, which is the trade-off we accept for this job.`));
  return panel("tree", "Step 4", info, body, null);
}

function forestPanel(rep, info) {
  const F = rep.forest;
  const body = h("div", { class: "stack" },
    h("p", null, `${F.n_trees} trees, each trained on a random sample of workers and a random subset of features, vote on the price. Where trees agree the range is narrow. Where they disagree (an unusual worker) it widens. We scale the disagreement once so that about 90% of workers fall inside their range.`),
    h("div", { class: "mlkpis" }, h("div", null, h("b", null, `${Math.round(F.coverage * 100)}%`), h("span", null, "of unseen workers fall inside their range")), h("div", null, h("b", null, rs(F.avg_width)), h("span", null, "average width of the range")), h("div", null, h("b", null, rs(F.oob_rmse)), h("span", null, "out-of-bag error (free check)"))),
    h("h3", null, "What the forest relies on (permutation importance)"),
    bars(F.importance.map((i) => ({ label: i.label, value: i.pct, text: i.pct + "%" }))),
    h("p", { class: "mlfact" }, "Product use: the price range under every estimate, and the interactions the simple models miss (a cook's experience matters more than a maid's, and Mumbai's premium areas add extra)."));
  return panel("forest", "Step 5", info, body, null);
}

function boostPanel(rep, info) {
  const G = rep.boost;
  const body = h("div", { class: "stack" },
    h("p", null, `Start with the average pay. Then add a small tree that corrects the biggest mistakes, then another that corrects what is left, and so on. We stopped at ${G.best_iter} trees (learning rate ${G.lr}, depth ${G.depth}) because the error on held-back workers stopped improving.`),
    lineChart({ x: G.curve.map((c) => c.n), series: [{ name: "Error on training workers", values: G.curve.map((c) => c.train), cls: "c3" }, { name: "Error on held-back workers", values: G.curve.map((c) => c.val), cls: "c1" }],
      label: "Boosting error against the number of trees", vline: { x: G.best_iter, label: "stop here" }, xLabel: "Number of trees" }),
    h("h3", null, "What boosting relies on"), bars(G.importance.map((i) => ({ label: i.label, value: i.pct, text: i.pct + "%" }))),
    h("p", { class: "mlfact" }, `Product use: the headline price (the champion by cross-validated error is ${rep.leaderboard.find((b) => b.key === rep.champion).name}).`));
  return panel("boost", "Step 6", info, body, null);
}

function tryIt(rep) {
  const sk = select(Object.entries(SKILL), "cook"), city = select(["Pune", "Mumbai", "Sangli"], "Pune");
  const exp = h("input", { type: "range", min: 0, max: 20, value: 8, "aria-label": "Years of experience" }), rt = h("input", { type: "range", min: 25, max: 50, value: 42, "aria-label": "Rating" });
  const ver = h("input", { type: "checkbox", checked: true, "aria-label": "ID verified" });
  const out = h("div", { class: "stack", "aria-live": "polite" }), lab = (t, c) => h("label", null, t, c);
  let timer;
  const run = () => { clearTimeout(timer); timer = setTimeout(async () => {
    try {
      const r = await get(`/estimate?skill=${sk.value}&city=${city.value}&experience=${exp.value}&rating=${rt.value / 10}&verified=${ver.checked ? 1 : 0}`);
      const roles = Object.fromEntries(rep.roles.map((x) => [x.key, x]));
      out.replaceChildren(
        h("div", { class: "figure" }, rs(r.salary) + " / month", h("small", { class: "muted" }, `Range ${rs(r.low)} to ${rs(r.high)} · headline from ${r.model_name}`)),
        h("div", { class: "tbl-wrap" }, h("table", { class: "arch-table" }, h("thead", null, h("tr", null, ["Model", "Its job", "Says"].map((c) => h("th", null, c)))),
          h("tbody", null, rep.roles.map((x) => h("tr", { class: x.key === r.model ? "win" : "" }, h("th", { scope: "row" }, x.name), h("td", null, x.job), h("td", null, h("b", null, rs(r.by_model[x.key])))))))),
        h("h3", null, "Why this price? (decision tree)"),
        h("p", null, r.why.steps.length ? r.why.steps.map((s, i) => (i ? " → " : "") + s).join("") : "All workers", h("br"), h("small", { class: "muted" }, `Workers like this earn about ${rs(r.why.value)} (${r.why.n} similar workers in the data).`)));
    } catch (e) { out.textContent = e.message; }
  }, 120); };
  [sk, city, exp, rt, ver].forEach((e) => e.addEventListener("input", run)); run();
  return h("section", { class: "card stack", id: "try" }, h("h2", { style: "margin:0" }, "Try it: all six models on one worker"),
    h("p", { class: "muted" }, "Change a value and watch each model answer. Facts we do not ask here (jobs completed, languages, bio length) are filled with typical values."),
    h("div", { class: "fields" }, lab("Skill", sk), lab("City", city), lab("Years of experience", exp), lab("Rating", rt), lab("ID verified", ver)), out);
}

export default function mllab({ loggedIn }) {
  const body = h("div", null, h("p", { class: "muted" }, "Loading the model report…"));
  get("/ml/report").then((rep) => {
    const info = Object.fromEntries(rep.roles.map((r) => [r.key, r]));
    const m = rep.meta, imp = rep.improvement;
    body.replaceChildren(
      h("div", { class: "mlkpis hero-kpis" },
        h("div", null, h("b", null, rs(imp.rmse_before)), h("span", null, "typical error of the old straight-line model")),
        h("div", null, h("b", null, rs(imp.rmse_after)), h("span", null, `typical error now (${imp.pct}% lower)`)),
        h("div", null, h("b", null, rs(m.error_floor)), h("span", null, "the best any model could do on this data (random noise)"))),
      h("p", { class: "muted", style: "max-width:70ch" }, m.data + " Because we know the true pricing rule that generated it, we can also measure how close each model gets. When real bookings arrive, `flask train-models` retrains everything on them."),
      h("nav", { class: "chips", "aria-label": "Sections" }, [["board", "Leaderboard"], ["lasso", "Lasso"], ["ridge", "Ridge"], ["poly", "Polynomial"], ["tree", "Decision Tree"], ["forest", "Random Forest"], ["boost", "Boosting"], ["try", "Try it"]]
        .map(([id, t]) => h("a", { class: "chip", href: "#/ml", onClick: (e) => { e.preventDefault(); document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }); } }, t))),
      h("section", { class: "card stack", id: "pipe" }, h("h2", { style: "margin:0" }, "How the six work together"),
        h("ol", { class: "archflow" }, ["Worker facts", "Lasso picks features", "Ridge · Polynomial · Tree · Forest · Boosting learn pay", "Best by cross-validation = price", "Forest spread = range", "Tree = reasons"].map((s) => h("li", null, s)))),
      leaderboard(rep), lassoPanel(rep, info.lasso), ridgePanel(rep, info.ridge), polyPanel(rep, info.poly), treePanel(rep, info.tree), forestPanel(rep, info.forest), boostPanel(rep, info.boost), tryIt(rep));
  }).catch((e) => body.replaceChildren(h("p", { class: "badge bad" }, e.message)));
  return h("div", null,
    h("header", { class: "top" }, h("a", { class: "brand", href: "#" }, brandGlyph(), h("span", null, "Home", h("b", null, "Match"))),
      h("div", { class: "tools" }, h("a", { class: "btn ghost sm", href: "#/architecture" }, "How it is built"), h("a", { class: "btn ghost sm", href: "#" }, loggedIn ? "Back to the app" : "Back to home"))),
    h("main", { class: "archpage mlpage" }, h("h1", { class: "page-title" }, "How our pricing AI works"),
      h("p", { class: "muted", style: "max-width:62ch" }, "A fair monthly price for every worker, from six algorithms that each do a different job. Real numbers from the trained models, not a mock-up."), body));
}
