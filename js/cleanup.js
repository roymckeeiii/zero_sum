import { $, acctChip, api, esc, fmt, partlyDone, S, stamp, when } from "./common.js";

/* ------------------------------------------------------------------ cleanup */
const STATUS = { UNSUBSCRIBED: "unsubscribed", AUTO_ARCHIVED: "auto-archived / quarantined", APPROVED: "kept" };
const MENU = [["Unsubscribe", ["unsubscribe", "unsub_archive", "unsub_quarantine", "unsub_delete"]],
  ["Without unsubscribing", ["autoarchive", "quarantine", "archive"]], ["Remove", ["delete", "block", "spam"]]];
const LABELS = { unsubscribe: "Unsubscribe", unsub_archive: "Unsubscribe & archive", unsub_quarantine: "Unsubscribe & quarantine",
  quarantine: "Quarantine", unsub_delete: "Unsubscribe & delete", autoarchive: "Auto-archive", archive: "Archive", delete: "Delete all", block: "Block", spam: "Spam" };
const TIPS = { unsubscribe: "Unsubscribe only (one-click where offered); mail already there stays where it is",
  unsub_delete: "Unsubscribe, move all mail from this sender to Trash, and send anything that still arrives to Trash",
  unsub_archive: "Unsubscribe, archive what is in the inbox, and keep anything that still arrives out of the inbox",
  unsub_quarantine: "Unsubscribe, and hold their mail (now and future) on the Quarantine tab for review",
  quarantine: "Hold their mail (now and future) on the Quarantine tab, out of the inbox, to review and clear in bulk",
  autoarchive: "Skip the inbox from now on (Gmail filter), and archive what is there", archive: "Archive what is in the inbox now",
  delete: "Move all mail from this sender to Trash (Gmail empties Trash after 30 days)",
  block: "Move all mail from this sender to Trash, and send future mail straight to Trash (Gmail filter)",
  spam: "Report all mail from this sender as spam (also trains Gmail's spam filter)" };
const CONFIRM = { unsub_delete: "Unsubscribe and move ALL mail from", delete: "Move ALL mail from", block: "Move ALL mail from",
  spam: "Report ALL mail from" };
// Future mail is handled by a Gmail filter on from:, which Gmail matches loosely (a display name or a longer address
// containing it matches too); only mail already there is checked message by message. The confirm says so.
export const LOOSE = "\n\nFuture mail is matched by Gmail's own from: filter, which can also catch mail that only shows this address in its sender name.";
function confirmText(a, s) {  // every removal action asks first (Roy, 11-07)
  const n = `${s.addr} (${s.accounts.length} account(s))`;  // how many emails: counted in Gmail, shown under the text
  if (CONFIRM[a]) return `${CONFIRM[a]} ${n}` + (a === "spam" ? " as spam?" : " to Trash?") +
    (["block", "unsub_delete"].includes(a) ? " Future mail from this sender will go straight to Trash." + LOOSE : "");
  if (a === "protect") return `Protect ${s.addr}? Zero Sum will refuse to unsubscribe, archive, delete or block anything from it, now and in future, and Gmail will never send it to Spam (in every account).`;
  const t = { unsubscribe: `Unsubscribe from ${n}?`, unsub_archive: `Unsubscribe from ${n} and archive their mail? Future mail skips the inbox.`,
    unsub_quarantine: `Unsubscribe from ${n} and move their mail to Quarantine? Future mail goes there too.`,
    quarantine: `Move mail from ${n} to Quarantine? Future mail goes there too.`,
    autoarchive: `Archive mail from ${n}? Future mail skips the inbox.`, archive: `Archive what is in the inbox from ${n}?` }[a];
  return t && ["unsub_archive", "unsub_quarantine", "quarantine", "autoarchive"].includes(a) ? t + LOOSE : t;
}
export async function loadSenders() {
  const p = new URLSearchParams({ q: $("#c-q").value, days: $("#c-days").value, hide: $("#c-handled").checked ? "0" : "1" });
  let d;
  try { d = await api(`/api/senders?${p}`); } catch (e) { $("#c-table").innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  const c = d.collect, done = c.filter((x) => x.backfill_done).length, msgs = c.reduce((n, x) => n + x.messages, 0);
  $("#c-status").innerHTML = `History collected: ${fmt(msgs)} emails across ${c.length} accounts; ${done}/${c.length} fully back-filled
    (older mail is back-filled a few hundred messages per account each run).` + c.filter((x) => x.error).map((x) => `<div class="err">${esc(x.email)}: ${esc(x.error)}</div>`).join("")
    + ((d.protectPending || []).length ? `<div class="err">Protection not finished in Gmail yet (tried again later; Zero Sum's own filters may still move this mail; protect a sender again to retry now):
      ${d.protectPending.map((p) => `${esc(p.key)} in ${esc(p.email)}${p.gaveUp ? " (gave up" + (p.error ? `: ${esc(p.error)}` : "") + ")"
        : p.error ? ` (${esc(p.error)})` : ""}`).join("; ")}</div>` : "");
  if (!d.senders.length) { $("#c-table").innerHTML = `<div class="empty">No senders yet${msgs ? " match" : ": history is still being collected"}.</div>`; return; }
  S.senders = d.senders;
  $("#c-table").innerHTML = `<table><thead><tr><th>Sender</th><th class="num">Emails</th><th class="num">Read</th>
    <th class="num">In inbox</th><th>Accounts</th><th>Last</th><th>Apply to every account</th></tr></thead><tbody>` +
    d.senders.map((s, i) => `<tr data-row="${i}"><td class="who" data-peek="${i}" title="Show the 20 most recent emails" tabindex="0" role="button" aria-label="${esc(`Show the 20 most recent emails from ${s.name || s.addr}`)}">
      <span class="caret">▸</span> <b>${esc(s.name || s.addr)}</b><br><span class="note">${esc(s.addr)}</span></td>
      <td class="num" data-k="Emails">${fmt(s.count)}</td><td class="num" data-k="Read">${s.readPct}%</td><td class="num" data-k="In inbox">${fmt(s.inbox)}</td>
      <td class="accs">${s.accounts.map((a) => `${acctChip(a.id, a.email)}${a.status ? `<span class="note">${STATUS[a.status] || a.status}</span> ` : ""}`).join("")}</td>
      <td class="note last">${when(s.last)}</td>
      <td class="acts-cell">${s.protected ? '<span class="chip prot">protected</span> ' : ""}
        <div class="grp"><button data-i="${i}" data-a="${s.protected ? "unprotect" : "protect"}" title="Protected senders are never archived, deleted or blocked in bulk">${s.protected ? "Unprotect" : "Protect"}</button>
          <button data-i="${i}" data-a="star" title="Star what is in the inbox, and future mail (Gmail filter)">Auto-star</button>
          <button data-i="${i}" data-a="unstar" title="Remove the auto-star filter and the stars">Un-star</button>
          <button data-i="${i}" data-a="keep" title="Mark as wanted in Inbox Zero (hides it here)">Keep</button>
          ${S.ai && !s.protected ? `<button data-i="${i}" data-ai="1" title="Let AI read this sender's subjects and suggest what to keep and what to clear">✨ AI suggest</button>` : ""}</div>
        <div class="grp"><select class="cleanup" data-i="${i}" ${s.protected ? "disabled title='Protected sender'" : ""}>
          <option value="">Clean up…</option>${MENU.map(([g, acts]) => `<optgroup label="${g}">${acts.map((a) =>
            `<option value="${a}" title="${esc(TIPS[a])}">${LABELS[a]}</option>`).join("")}</optgroup>`).join("")}</select></div></td></tr>`).join("") + "</tbody></table>";
  /* a long protected list (a pasted keep-list is ~90 entries) folds to one line; it stays open across re-renders */
  const chips = d.protected.map((k) => `<span class="chip prot">${esc(k)}
    <button class="x" data-unprot="${esc(k)}" title="Unprotect">×</button></span>`).join("");
  const n = d.protected.length, domains = d.protected.filter((k) => k.startsWith("@")).length;
  const open = $("#c-prot details") ? $("#c-prot details").open : false;
  $("#c-prot").innerHTML = !n ? "" : n <= PROT_INLINE ? "Protected: " + chips
    : `<details${open ? " open" : ""}><summary>Protected: ${n} senders (${domains} domain${domains === 1 ? "" : "s"}, ${n - domains}
      address${n - domains === 1 ? "" : "es"})</summary><div class="prot-list">${chips}</div></details>`;
}
const PROT_INLINE = 6;
/* confirmation dialog, with "keep emails whose subject contains" for actions that clear mail */
const KEEPABLE = ["unsub_archive", "unsub_quarantine", "unsub_delete", "autoarchive", "quarantine", "archive", "delete", "block", "spam"];
const NO_COUNT = ["protect", "unprotect", "keep", "reset"];   // e.g. "AI suggest" answering protect: nothing to count
function askDialog(a, s, ai) {
  const d = $("#dlg"), text = confirmText(a, s);
  if (!text && !ai) return Promise.resolve({ keep: [] });
  $("#dlg-title").textContent = `${LABELS[a] || a}: ${s.addr}`;
  $("#dlg-text").textContent = text || "";
  $("#dlg-keep-row").hidden = !KEEPABLE.includes(a);
  $("#dlg-keep").value = ai ? ai.keep_words.join(", ") : "";
  $("#dlg-ai").innerHTML = ai ? `<p><b>AI suggests: ${esc(LABELS[ai.action] || ai.action)}</b>${ai.keep_words.length ? `, keeping subjects with
    <i>${ai.keep_words.map(esc).join(", ")}</i>` : ""}. ${esc(ai.reason)}</p><p class="note">From ${ai.sampled} recent emails (${esc(ai.model)}).
    Green = kept, the rest gets the action:</p><ul class="subjects">` + ai.subjects.slice(0, 25).map((x) =>
    `<li class="${x.kept ? "kept" : ""}" data-s="${esc(x.subject)}">${x.count}× ${esc(x.subject)}</li>`).join("") + "</ul>" : "";
  $("#dlg-ok").textContent = LABELS[a] || "Confirm";
  $("#dlg-ok").className = ["unsub_delete", "delete", "block", "spam"].includes(a) ? "danger" : "primary";
  const preview = () => {  // live: which sample subjects the typed keep words would keep
    const w = $("#dlg-keep").value.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
    // the subject alone: the shown text starts with the count ("12× ..."), which a number keep word would match
    d.querySelectorAll(".subjects li").forEach((li) => li.classList.toggle("kept", subjectHas(w, li.dataset.s ?? "")));
  };
  /* the real number this action will touch: counted by the server with the same Gmail searches the action runs
     (every folder, every year), not the "recent emails" figure of the list; recounted when the keep words change */
  let countT = 0, countSeq = 0;
  const count = async () => {
    const seq = ++countSeq, el = $("#dlg-count");
    if (!text || NO_COUNT.includes(a)) { el.textContent = ""; return; }   // these move no existing mail
    el.textContent = "Counting what this will touch in Gmail…";
    try {
      const r = await api("/api/sender/preview", { addr: s.addr, action: a,
        keep: $("#dlg-keep").value.split(",").map((x) => x.trim()).filter(Boolean) });
      if (seq === countSeq) el.textContent = previewText(r);
    } catch (err) { if (seq === countSeq) el.textContent = `Could not count what this will touch: ${err.message}`; }
  };
  $("#dlg-keep").oninput = () => { preview(); clearTimeout(countT); countT = setTimeout(count, 700); };
  count();
  d.returnValue = "";   // Escape closes without setting it: a stale "ok" from the last dialog would run this action
  d.showModal();
  return new Promise((res) => {
    d.onclose = () => res(d.returnValue === "ok" ? { keep: $("#dlg-keep").value.split(",").map((x) => x.trim()).filter(Boolean) } : null);
  });
}
/* "1,234 emails (a@x: 1,000 · b@y: 234)" for one step of /api/sender/preview; "or more" when the count was capped,
   "up to" when some senders were not looked up (mail the local history does not have yet) */
export function stepText(st) {
  const upto = (n, u) => u ? `${fmt(n)}, up to ${fmt(n + u)}` : fmt(n);
  const one = (x) => x.error ? `${x.email}: count failed` : `${x.email}: ${upto(x.count, x.unchecked)}${x.capped ? "+" : ""}`;
  const u = st.unchecked || 0;
  return `${upto(st.total, u)}${st.capped ? " or more" : ""} email${st.total + u === 1 && !st.capped ? "" : "s"}` +
    (st.accounts.length ? ` (${st.accounts.map(one).join(" · ")})` : "") + (st.failed ? " — some accounts could not be counted" : "");
}
function previewText(r) {
  if (!r.steps.length) return "This changes no existing mail.";
  const main = r.steps[0], kept = r.steps.find((x) => x.what === "kept and starred");
  return `In Gmail right now this touches ${stepText(main)}, in every folder and year` +
    (kept ? `; ${stepText(kept)} kept and starred.` : ".") +
    (main.accounts.some((x) => x.count + (x.unchecked || 0) > r.max) ? ` One action handles at most ${fmt(r.max)} per account.` : "");
}
async function runSender(s, a, b, ai) {
  const ok = await askDialog(a, s, ai);
  if (!ok) return;
  if (b) { b.disabled = true; b.textContent = "…"; }
  try {
    const r = await api("/api/sender", { addr: s.addr, action: a, keep: ok.keep });
    S.lastSender = s;
    const next = ["delete", "quarantine", "block", "archive", "unsubscribe"].filter((x) => x !== a)
      .map((x) => `<button data-next="${x}" class="${["delete", "block"].includes(x) ? "danger" : ""}">${LABELS[x]}</button>`).join(" ");
    $("#c-result").innerHTML = `<div class="card"><b>${esc(LABELS[a] || a)}: ${esc(s.addr)}</b>
      ${s.protected ? "" : `<div class="grp" style="margin:6px 0">Next for this sender: ${next}</div>`}${partlyDone(r)}<ul>` +
      r.results.map((x) => `<li class="${x.ok ? "" : "err"}">${esc(x.email)}: ${esc(x.note)}</li>`).join("") + "</ul>" +
      (r.manual.length ? `<p>Finish unsubscribing by opening these (one per account):</p><ul>` +
        r.manual.map((m) => `<li>${esc(m.email)}: <a href="${esc(m.url)}" target="_blank" rel="noopener noreferrer">${esc(m.url.slice(0, 80))}</a></li>`).join("") + "</ul>" : "") + "</div>";
  } catch (err) { $("#c-result").innerHTML = `<div class="err">${esc(err.message)}</div>`; }
  forgetRecent(s.addr);
  loadSenders();
}
/* Undo: every bulk change is recorded with the messages it touched (gmailops.py _record) */
function undoWhat(a) {
  if (a.add.includes("TRASH")) return "moved to Trash";
  if (a.add.includes("SPAM")) return "reported as spam";
  if (a.add.includes("STARRED")) return "starred";
  if (a.remove.includes("STARRED")) return "unstarred";
  if (a.add.includes("INBOX")) return "returned to the inbox";
  if (a.add.length) return "moved to Quarantine";
  return a.remove.includes("INBOX") ? "archived" : "changed";
}
async function loadUndo() {
  let d;
  try { d = await api("/api/undo"); } catch (e) { $("#c-undo").innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  $("#c-undo").innerHTML = d.actions.length ? `<p>Each line is one bulk change of the last ${d.days} days. Undo puts those
    messages back where they were. It does not remove filters: use Keep or Reset on the sender for that.</p><ul class="ops">` +
    d.actions.map((a) => `<li><span class="note">${esc(stamp(a.at))}</span> ${esc(a.email)}:
      <b>${fmt(a.count)}</b> ${undoWhat(a)}${a.note ? ` (${esc(a.note)})` : ""}
      ${a.undone ? `<span class="note">undone</span>` : `<button data-undo="${Number(a.id)}">Undo</button>`}</li>`).join("") + "</ul>"
    : "No bulk changes recorded yet.";
}
$("#c-undo").onclick = async (e) => {
  const id = e.target.dataset && e.target.dataset.undo;
  if (!id || !confirm("Put these messages back where they were?")) return;
  e.target.disabled = true;
  try { const r = await api("/api/undo", { id: Number(id) }); $("#c-result").innerHTML = `<div class="card">${fmt(r.restored)} messages restored${r.note ? `; ${esc(r.note)}` : ""}.</div>`; }
  catch (err) { $("#c-result").innerHTML = `<div class="err">${esc(err.message)}</div>`; }
  forgetRecent(); loadUndo(); loadSenders();
};
$("#c-undo-box").ontoggle = () => { if ($("#c-undo-box").open) loadUndo(); };

/* 20 most recent emails from a sender, as a list (shared by Cleanup and AI Cleanup) */
// A failed read is not kept (the next peek asks again), and a sender's entry is dropped once an action moves its mail.
const recentCache = {};
export async function recent(addr) {
  if (!recentCache[addr]) recentCache[addr] = api(`/api/sender/recent?addr=${encodeURIComponent(addr)}&n=20`).then((d) => d.items)
    .catch((err) => { delete recentCache[addr]; throw err; });
  return recentCache[addr];
}
export function forgetRecent(addr) {   // no address: every sender (undo and Quarantine can touch any of them)
  for (const k of addr ? [addr] : Object.keys(recentCache)) delete recentCache[k];
}
export function recentList(items, tag) {
  if (!items.length) return `<div class="note">No mail found.</div>`;
  return `<div class="peek">` + items.map((it) => {
    const t = tag ? tag(it) : null;
    return `<div class="pm">${acctChip(it.account, it.email)}<span class="s"><b>${esc(it.subject)}</b> <span class="note">${esc(it.snippet)}</span></span>
      ${t ? `<span class="chip act-${esc(t.action)}">${esc(t.text)}</span>` : ""}<span class="note">${when(it.ts)}</span></div>`;
  }).join("") + "</div>";
}
async function togglePeek(row, addr, cols) {
  const next = row.nextElementSibling;
  if (next && next.classList.contains("peek-row")) { next.remove(); row.querySelector(".caret").textContent = "▸"; return; }
  row.querySelector(".caret").textContent = "▾";
  const tr = document.createElement("tr"); tr.className = "peek-row";
  tr.innerHTML = `<td colspan="${cols}"><div class="note">Loading the 20 most recent emails…</div></td>`;
  row.after(tr);
  try { tr.firstChild.innerHTML = recentList(await recent(addr)); } catch (err) { tr.firstChild.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
}
$("#c-table").onclick = async (e) => {
  const peek = e.target.closest("td[data-peek]");
  if (peek) return togglePeek(peek.parentElement, S.senders[+peek.dataset.peek].addr, 7);
  const aiB = e.target.closest("button[data-ai]");
  if (aiB) {
    const s = S.senders[+aiB.dataset.i];
    aiB.disabled = true; aiB.textContent = "✨ Thinking…";
    try {
      const sug = await api("/api/ai/suggest", { addr: s.addr });
      if (sug.action === "keep") { $("#c-result").innerHTML = `<div class="card"><b>AI: keep ${esc(s.addr)}.</b> ${esc(sug.reason)}</div>`; }
      else await runSender(s, sug.action, null, sug);
    } catch (err) { $("#c-result").innerHTML = `<div class="err">${esc(err.message)}</div>`; }
    aiB.disabled = false; aiB.textContent = "✨ AI suggest";
    return;
  }
  const b = e.target.closest("button[data-a]");
  if (!b) return;
  await runSender(S.senders[+b.dataset.i], b.dataset.a, b);
};
$("#c-table").onchange = (e) => {  // the "Clean up…" menu runs the chosen action through the button handler
  const sel = e.target.closest("select.cleanup");
  if (!sel || !sel.value) return;
  const btn = document.createElement("button");
  btn.dataset.i = sel.dataset.i; btn.dataset.a = sel.value; sel.value = "";
  $("#c-table").appendChild(btn); btn.click(); btn.remove();
};
let ct;
$("#c-q").oninput = () => { clearTimeout(ct); ct = setTimeout(loadSenders, 400); };
$("#c-days").onchange = loadSenders; $("#c-handled").onchange = loadSenders;
$("#c-result").onclick = (e) => {
  const n = e.target.closest("button[data-next]");
  if (!n || !S.lastSender) return;
  S.senders.push(S.lastSender);  // reuse the table's handler for the sender just handled, even if it is now hidden
  const btn = document.createElement("button");
  btn.dataset.i = S.senders.length - 1; btn.dataset.a = n.dataset.next;
  $("#c-table").appendChild(btn); btn.click(); btn.remove();
};
$("#c-prot").onclick = async (e) => {
  const x = e.target.closest("button[data-unprot]");
  if (!x) return;
  await api("/api/sender", { addr: x.dataset.unprot, action: "unprotect" }).catch((err) => alert(err.message));
  loadSenders();
};
$("#c-protect-many").onclick = async () => {
  const d = $("#dlg-protect");
  $("#dlg-protect-text").value = "";
  d.returnValue = "";   // as in askDialog: Escape must not reuse the last "ok"
  d.showModal();
  const ok = await new Promise((res) => { d.onclose = () => res(d.returnValue === "ok"); });
  const text = $("#dlg-protect-text").value;
  if (!ok || !text.trim()) return;
  try {
    const r = await api("/api/protect/bulk", { text });
    $("#c-result").innerHTML = `<div class="card">${fmt(r.protected)} sender(s) protected. Gmail "never spam" filters are being added in the background.` +
      (r.rejected.length ? `<br><span class="note">Not read as an address or domain: ${r.rejected.map(esc).join(", ")}</span>` : "") + "</div>";
  } catch (err) { $("#c-result").innerHTML = `<div class="err">${esc(err.message)}</div>`; }
  loadSenders();
};
$("#c-protect-btn").onclick = async () => {
  const v = $("#c-protect").value.trim().toLowerCase();
  if (!v) return;
  try { await api("/api/sender", { addr: v, action: "protect" }); $("#c-protect").value = ""; } catch (err) { alert(err.message); }
  loadSenders();
};
$("#c-collect").onclick = async () => { const r = await api("/api/collect", {}).catch(() => null);
  $("#c-status").textContent = r && r.running ? "A collection is already running: refresh in a minute." : "Collecting… refresh in a minute."; };

/* Whole-word match, as the applied Gmail search subject:(word) does (guard.py subject_has): a substring test showed
   "Reorder now" as kept by "order", and Gmail then gave it the destructive action. */
export function subjectHas(words, subject) {
  const sub = String(subject || "").toLowerCase();
  return (words || []).some((w) => {
    w = String(w || "").trim().toLowerCase().replace(/\s+/g, " ");
    if (!w) return false;
    const body = w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/ /g, "\\s+");
    return new RegExp(`(?<![\\p{L}\\p{N}])${body}(?![\\p{L}\\p{N}])`, "u").test(sub);
  });
}
