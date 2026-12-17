import { $, acctChip, api, esc, S, setSlots, slotOf, when } from "./common.js";

/* ------------------------------------------------------------------ inbox */
// The search tools are drawn once and never redrawn: the account list refreshes after every action, after a message
// is opened (mark read) and every two minutes, and redrawing the search box under the cursor used to drop its focus,
// so the rest of a word typed into it ran as shortcuts ("e" archives, "#" deletes).
let toolsDrawn = false;
function drawTools() {
  toolsDrawn = true;
  $("#accounts").innerHTML = `<div id="acc-links" style="display:contents"></div><div class="tools"><input type="search" id="q" placeholder="Search (Gmail syntax)" aria-label="Search all accounts (Gmail syntax)">
      <select id="scope" title="Where to search"><option value="inbox">Inbox</option><option value="all">All mail</option>
        <option value="sent">Sent</option><option value="label">A label…</option><option value="spamtrash">Spam &amp; Trash</option></select>
      <input type="search" id="label" placeholder="Label name" aria-label="Label name" hidden><label><input type="checkbox" id="unread"> Unread only</label>
      <button id="refresh">Refresh (r)</button></div><div id="acc-err" style="display:contents"></div>`;
  $("#q").value = S.q || ""; $("#unread").checked = !!S.unreadOnly;
  $("#scope").value = scopeOf(); $("#label").value = S.label || ""; $("#label").hidden = S.scope !== "label";
  $("#scope").onchange = (e) => { S.scope = e.target.value; S.limit = 30; $("#label").hidden = S.scope !== "label"; if (S.scope !== "label" || S.label) loadList(); };
  $("#label").oninput = (e) => { S.label = e.target.value.trim(); clearTimeout(t); t = setTimeout(() => S.label && loadList(), 400); };
  let t;
  $("#q").oninput = (e) => { S.q = e.target.value; clearTimeout(t); t = setTimeout(() => loadList(), 400); };
  $("#unread").onchange = (e) => { S.unreadOnly = e.target.checked; loadList(); };
  $("#refresh").onclick = () => { loadAccounts(); loadList(true); };
}
export async function loadAccounts() {
  let failed = null;  // a failed load is not "no accounts": say what went wrong instead
  try { S.accounts = await api("/api/accounts"); } catch (e) { S.accounts = []; failed = e.message; }
  setSlots(S.accounts);
  if (!toolsDrawn) drawTools();
  const total = S.accounts.reduce((n, a) => n + (a.unread || 0), 0);
  $("#acc-links").innerHTML = `<a href="#" data-id="" class="${S.account ? "" : "on"}" aria-current="${S.account ? "false" : "true"}"><span>All accounts</span><span class="n">${total || ""}</span></a>` +
    S.accounts.map((a) => `<a href="#" data-id="${esc(a.id)}" class="${a.id === S.account ? "on" : ""} ${a.ok ? "" : "bad"}" aria-current="${a.id === S.account ? "true" : "false"}" title="${esc(a.ok ? a.email : a.error)}">
      <span><span class="dot" style="background:${slotOf(a.id)}"></span>${esc(a.email)}</span><span class="n">${a.ok ? a.unread || "" : "!"}</span></a>`).join("");
  $("#acc-err").innerHTML = failed ? `<div class="err">Could not load your accounts: ${esc(failed)}</div>`
    : !S.accounts.length ? `<div class="err">No linked accounts yet: add them in Inbox Zero.</div>` : "";
}

// The list view is the inbox; typing a search searches All mail unless a scope was picked.
const scopeOf = () => S.scope || (S.q ? "all" : "inbox");
// every scope, Inbox included, pages with per-account tokens (`next`)
export async function loadList(keepSel, page) {
  const scope = scopeOf();
  if ($("#scope")) $("#scope").value = scope;
  const p = new URLSearchParams({ limit: S.limit, account: S.account, q: S.q || "", unread: S.unreadOnly ? "1" : "0", scope });
  if (scope === "label") p.set("label", S.label || "");
  if (page) p.set("page", page);
  if (!keepSel && !page) $("#list").innerHTML = `<div class="empty">Loading…</div>`;
  // a slower answer to an older search (or its Load more) must not land in the list of a newer one
  const req = (S.req = (S.req || 0) + 1);
  let d;
  try { d = await api(`/api/messages?${p}`); } catch (e) { if (req === S.req) $("#list").innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  if (req !== S.req) return;
  const selId = keepSel && S.items[S.sel] ? S.items[S.sel].id : null;
  if (page) {  // append, newest first, without repeating a message already shown
    const seen = new Set(S.items.map((i) => `${i.account}/${i.id}`));
    d.items = [...S.items, ...d.items.filter((i) => !seen.has(`${i.account}/${i.id}`))].sort((a, b) => b.ts - a.ts);
    const errs = new Map([...(S.errors || []), ...d.errors].map((x) => [x.email, x]));  // one warning per account
    d.errors = [...errs.values()];
  }
  S.items = d.items; S.errors = d.errors; S.next = d.next || "";
  S.more = !!S.next; S.paged = !!page;  // pages added with Load more: the 2-minute refresh leaves them alone
  S.sel = selId ? S.items.findIndex((i) => i.id === selId) : -1;
  redraw();
}

function row(it, i) {
  const chips = (it.rules || []).map((r) => `<span class="chip rule" title="Inbox Zero rule (${esc(r.status)})">${esc(r.name)}</span>`).join("") +
    it.labels.map((l) => `<span class="chip">${esc(l)}</span>`).join("");
  return `<div class="row ${it.unread ? "unread" : ""} ${i === S.sel ? "sel" : ""}" data-i="${i}" tabindex="0" aria-current="${i === S.sel ? "true" : "false"}"
    aria-label="${esc(`${it.unread ? "Unread. " : ""}${it.folder === "Sent" && it.to ? `To ${it.to}` : `From ${it.from}`}: ${it.subject}, ${when(it.ts)}`)}">
    <span class="dot" style="background:${slotOf(it.account)}"></span>
    <span class="from" title="${esc(it.folder === "Sent" && it.to ? `To: ${it.to}` : it.fromAddr)}">${it.starred ? '<span class="star" title="Starred">★</span> ' : ""}${it.protected ? '<span class="chip prot" title="Protected sender">protected</span>' : ""}${it.folder === "Sent" && it.to ? `To: ${esc(it.to)}` : esc(it.from)}</span><span class="when">${when(it.ts)}</span>
    <span class="acts"><button data-act="archive" title="Archive (e)">Archive</button>
      <button data-act="${it.starred ? "unstar" : "star"}" title="Star (s)">${it.starred ? "Unstar" : "Star"}</button>
      <button data-act="${it.unread ? "read" : "unread"}">${it.unread ? "Read" : "Unread"}</button>
      <button data-act="delete" title="Move to Trash (#)">Delete</button></span>
    <span class="subj">${esc(it.subject)}</span><span class="snip">${esc(it.snippet)}</span>
    <span class="chips">${S.account ? "" : acctChip(it.account, it.email)}${scopeOf() !== "inbox" && it.folder ? `<span class="chip folder" title="Folder">${esc(it.folder)}</span>` : ""}${chips}</span></div>`;
}

function redraw() {
  const focused = !!document.activeElement?.closest?.("#list .row");   // keep the keyboard where it was
  $("#list").innerHTML = (S.errors || []).map((e) => `<div class="err">${esc(e.email)}: ${esc(e.error)}</div>`).join("") +
    (S.items.length ? S.items.map(row).join("") : `<div class="empty">Nothing here.</div>`) +
    (S.more ? `<button id="more">Load more</button>` : "");
  if (focused && S.sel >= 0) $("#list").querySelector(`.row[data-i="${S.sel}"]`)?.focus?.();
  const more = $("#more");
  if (more) more.onclick = () => {
    loadList(true, S.next);
  };
}

async function act(i, action) {
  const it = S.items[i];
  if (!it) return;
  let res;
  try { res = await api("/api/action", { account: it.account, threadId: it.threadId, id: it.id, action }); }
  catch (e) { alert(`${action} failed: ${e.message}`); return; }
  if (action === "archive" || action === "delete") {
    // the selection follows the message, not its row number: the rows above it may be the ones going away.
    // Archive moves the thread; Delete moves only this message (the server refuses protected senders)
    const gone = action === "delete" ? (x) => x.id === it.id && x.account === it.account
      : (x) => x.threadId === it.threadId && x.account === it.account;
    const cur = S.items[S.sel], openGone = !!cur && gone(cur);
    const next = S.items.slice(0, Math.max(S.sel, 0)).filter((x) => !gone(x)).length;   // where the following one lands
    S.items = S.items.filter((x) => !gone(x));
    S.sel = openGone ? Math.min(next, S.items.length - 1) : cur ? S.items.indexOf(cur) : -1;
    redraw();
    // undo: out of Trash, or back in the inbox; but archiving a search result that was not in the inbox changed
    // nothing, and an "undo" would put it in the inbox for the first time
    // a delete is undone from its Undo-list entry: exactly the messages it moved come out of Trash
    const undoId = action === "delete" ? res?.undo : null;
    const undo = action === "delete" ? (undoId ? "undo" : null) : it.folder === "Inbox" ? "inbox" : null;
    toast(`${action === "delete" ? "Moved to Trash" : "Archived"}: ${esc(it.subject)}`, undo && "Undo",
      () => (undoId ? api("/api/undo", { id: undoId }) : api("/api/action", { account: it.account, threadId: it.threadId, action: undo }))
        .then(() => { loadList(true); loadAccounts(); })
        .catch((e) => alert(`Undo failed: ${e.message}`)));
    // another row was acted on: the open message stays open as it is, and no other message is opened (or marked read)
    if (openGone && S.sel >= 0) open(S.sel);
    else if (!cur || openGone) $("#reader").innerHTML = `<div class="empty">${action === "delete" ? "Deleted" : "Archived"}.</div>`;
  } else if (action === "star" || action === "unstar") { it.starred = action === "star"; redraw(); if (S.sel === i) open(i); }
  else { it.unread = action === "unread"; redraw(); }
  loadAccounts();
}

export function toast(html, label, fn) {
  let t = $("#toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; document.body.appendChild(t); }
  t.innerHTML = `<span>${html}</span>${label ? `<button>${esc(label)}</button>` : ""}`;
  t.style.display = "flex";
  if (label) t.querySelector("button").onclick = () => { fn(); t.style.display = "none"; };
  clearTimeout(toast.t); toast.t = setTimeout(() => { t.style.display = "none"; }, 8000);
}

// remote images load only for the one message they were allowed on (S.imagesFor): never for the next one opened,
// where a tracking pixel would tell its sender when and from where it was read
function frameDoc(m, images) {
  const imgs = images ? "img-src https: data:;" : "img-src data:;";
  // DNS prefetch is not covered by CSP: a <link rel="dns-prefetch"> in the mail would tell its sender it was opened
  return `<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="x-dns-prefetch-control" content="off"><meta http-equiv="Content-Security-Policy"
    content="default-src 'none'; style-src 'unsafe-inline'; ${imgs} font-src data:"><base target="_blank">
    <style>body{font:14px/1.5 system-ui,sans-serif;margin:16px;color:#1d2330;word-wrap:break-word}img{max-width:100%;height:auto}</style>
    </head><body>${m.body}</body></html>`;
}

async function open(i) {
  S.sel = i; redraw();
  const it = S.items[i], r = $("#reader");
  document.body.classList.add("reading");
  r.innerHTML = `<div class="empty">Loading…</div>`;
  // only the message opened last may fill the reader: its buttons and e/#/s/u act on the selection (S.sel), so an
  // older message answering late would be shown while the keys act on another one
  const req = (S.openReq = (S.openReq || 0) + 1);
  let m;
  try { m = await api(`/api/message?account=${encodeURIComponent(it.account)}&id=${encodeURIComponent(it.id)}`); }
  catch (e) { if (req === S.openReq) r.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  if (req !== S.openReq) return;
  const images = S.imagesFor === `${it.account}/${it.id}`;
  const gmailUrl = `https://mail.google.com/mail/?authuser=${encodeURIComponent(m.email)}#all/${encodeURIComponent(m.threadId)}`;
  r.innerHTML = `<div class="hd"><h2>${esc(m.subject || "(no subject)")}</h2>
    <div class="meta"><b>${esc(m.from)}</b><br>to ${esc(m.to)}${m.cc ? `, cc ${esc(m.cc)}` : ""}<br>${esc(m.date)} · ${acctChip(it.account, m.email)}</div>
    <div class="tools"><button id="r-archive">Archive<span class="key"> (e)</span></button><button id="r-star">${it.starred ? "Unstar" : "Star"}<span class="key"> (s)</span></button>
      <button id="r-unread">Mark unread<span class="key"> (u)</span></button><button id="r-delete">Delete<span class="key"> (#)</span></button>
      <a href="${gmailUrl}" target="_blank" rel="noopener"><button>Reply in Gmail ↗</button></a>
      ${m.kind === "html" ? `<button id="r-img">${images ? "Hide" : "Show"} images</button>` : ""}
      <button id="r-close" class="mobile">Close</button></div></div>` +
    (m.kind === "html" ? `<iframe sandbox="allow-popups allow-popups-to-escape-sandbox" referrerpolicy="no-referrer" title="Email body"></iframe>`
      : `<pre>${esc(m.body)}</pre>`);
  if (m.kind === "html") r.querySelector("iframe").srcdoc = frameDoc(m, images);
  $("#r-archive").onclick = () => act(S.sel, "archive");
  $("#r-unread").onclick = () => act(S.sel, "unread");
  $("#r-delete").onclick = () => act(S.sel, "delete");
  $("#r-star").onclick = () => act(S.sel, S.items[S.sel].starred ? "unstar" : "star");
  $("#r-close").onclick = () => document.body.classList.remove("reading");
  const img = $("#r-img");
  if (img) img.onclick = () => { S.imagesFor = images ? null : `${it.account}/${it.id}`; open(S.sel); };
  if (it.unread) { it.unread = false; redraw();
    api("/api/action", { account: it.account, threadId: it.threadId, action: "read" }).then(loadAccounts).catch(() => {}); }
}

$("#accounts").onclick = (e) => {
  const a = e.target.closest("a[data-id]");
  if (!a) return;
  e.preventDefault();
  S.account = a.dataset.id; S.limit = 30;
  loadAccounts(); loadList();
};
$("#list").onclick = (e) => {
  const el = e.target.closest(".row");
  if (!el) return;
  const i = +el.dataset.i, b = e.target.closest("button[data-act]");
  if (b) { e.stopPropagation(); act(i, b.dataset.act); } else open(i);
};
document.addEventListener("focusout", (e) => { if (e.target?.matches?.("input, select, textarea")) S.blurAt = Date.now(); });
document.onkeydown = (e) => {
  if ((e.key === "Enter" || e.key === " ") && e.target?.matches?.(".row[data-i], td.who[data-peek]")) { e.preventDefault(); e.target.click(); return; }
  if (S.tab !== "inbox" || ["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName) || e.target.isContentEditable || e.metaKey || e.ctrlKey || e.altKey) return;
  // a text field that lost its focus a moment ago (not by the person's choice): what they type is still meant for it
  if (e.target === document.body && Date.now() - (S.blurAt || 0) < 300) return;
  const n = S.items.length;
  if (e.key === "j" && n) open(Math.min(S.sel + 1, n - 1));
  else if (e.key === "k" && n) open(Math.max(S.sel - 1, 0));
  else if (e.key === "e" && S.sel >= 0) act(S.sel, "archive");
  else if (e.key === "u" && S.sel >= 0) act(S.sel, "unread");
  else if (e.key === "#" && S.sel >= 0) act(S.sel, "delete");
  else if (e.key === "s" && S.sel >= 0) act(S.sel, S.items[S.sel].starred ? "unstar" : "star");
  else if (e.key === "r") { loadAccounts(); loadList(true); }
  else if (e.key === "/") { e.preventDefault(); $("#q")?.focus(); }
};
