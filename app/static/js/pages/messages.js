import { h, empty, ago, initials, icon } from "../ui.js";
import { get, post } from "../api.js";
import { S } from "../state.js";

let poll;
export async function messages({ args }) {
  clearInterval(poll);
  const { conversations } = await get("/messages/conversations");
  const active = Number(args[0]) || null;
  const convs = h("div", { class: "convs card flat", role: "list" }, conversations.length ? conversations.map((c) => h("a", { href: "#/messages/" + c.id, "aria-current": c.id === active, role: "listitem" },
    h("div", { class: "avatar" }, initials(c.name)), h("div", null, h("b", null, c.name), h("br"), h("small", { class: "muted" }, (c.last || "No messages yet").slice(0, 40))))) : [empty("No conversations", "Chat opens after you request a booking.")]);
  const thread = h("div", { class: "thread card flat" });
  if (!active) thread.append(empty("Select a conversation", "Phone numbers shared in chat are hidden until the booking is active."));
  else await openThread(thread, active);
  return h("div", { class: "stack" }, h("h1", { style: "font-size:2rem" }, "Messages"), h("div", { class: "chat" + (active ? " open" : "") }, convs, thread));
}

async function openThread(box, id) {
  let last = 0; const list = h("div", { class: "msgs", "aria-live": "polite" });
  const inp = h("input", { placeholder: "Type a message…", "aria-label": "Message", maxlength: 500, autocomplete: "off" });
  const add = (ms) => { ms.forEach((m) => { list.append(h("div", { class: "msg" + (m.mine ? " me" : "") }, m.text, h("br"), h("small", { style: "opacity:.7" }, ago(m.at)))); last = m.id; }); if (ms.length) list.scrollTop = list.scrollHeight; };
  const load = async () => { try { const r = await get(`/messages/with/${id}?after=${last}`); if (!document.body.contains(list)) { clearInterval(poll); return r; } add(r.messages); return r; } catch { /* retry next tick */ } };
  const first = await get(`/messages/with/${id}`); add(first.messages);
  box.replaceChildren(h("div", { class: "row" }, h("a", { href: "#/messages", class: "btn ghost sm" }, "← Back"), h("h3", { style: "margin:0" }, first.other.name)), list,
    h("form", { class: "row", onSubmit: async (e) => { e.preventDefault(); const t = inp.value.trim(); if (!t) return; inp.value = ""; try { await post("/messages/with/" + id, { text: t }); await load(); } catch (x) { inp.value = t; const { toast } = await import("../ui.js"); toast(x.message, true); } } },
      h("div", { class: "grow" }, inp), h("button", { class: "btn gold", type: "submit", "aria-label": "Send" }, icon("send"))));
  list.scrollTop = list.scrollHeight;
  poll = setInterval(load, 4000);
}
