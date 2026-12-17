import { $, acctChip, api, esc, fmt, partlyDone, S, when } from "./common.js";
import { forgetRecent } from "./cleanup.js";

/* ------------------------------------------------------------------ quarantine */
export async function loadQuarantine() {
  $("#q-body").innerHTML = `<div class="empty">Loading…</div>`;
  let d;
  try { d = await api("/api/quarantine"); } catch (e) { $("#q-body").innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  S.quar = d;
  renderQuarantine();
}
function renderQuarantine() {
  const d = S.quar;
  $("#q-count").textContent = d.total || "";
  $("#q-summary").textContent = d.total ? `${fmt(d.total)} emails held in "${d.label}" across your accounts` +
    (d.shown < d.total ? ` (newest ${fmt(d.shown)} listed below; sender and "all" buttons act on every one).` : ".")
    : `Nothing in "${d.label}". Use Clean up… > Quarantine on the Cleanup tab to hold a sender's mail here.`;
  $("#q-body").innerHTML = (d.errors || []).map((e) => `<div class="err">${esc(e.email)}: ${esc(e.error)}</div>`).join("") +
    d.senders.map((g, gi) => `<div class="qgroup"><div class="qh">
      <label><input type="checkbox" data-group="${gi}" aria-label="${esc(`Select every listed email from ${g.name || g.addr}`)}"></label>
      <span class="who"><b>${esc(g.name || g.addr)}</b> <span class="note">${esc(g.addr)} · ${g.count}${d.shown < d.total ? "+" : ""} email(s)</span><br>
        ${g.accounts.map((a) => acctChip(a.id, a.email)).join("")}</span>
      ${g.actionable === false ? `<span class="note">No plain sender address: tick its emails to act on them.</span>`
        : `<button data-qa="release" data-g="${gi}" title="Back where it was (the inbox, or the archive), and stop quarantining this sender">Release sender</button>
      <button data-qa="archive" data-g="${gi}">Archive</button><button data-qa="delete" data-g="${gi}" class="danger">Delete</button>`}</div>` +
      g.items.slice(0, g.open ? 1000 : 5).map((it, ii) => `<div class="qm"><input type="checkbox" data-g="${gi}" data-ii="${ii}" aria-label="${esc(`Select: ${it.subject}`)}">
        ${acctChip(it.account, it.email)}<span class="s">${esc(it.subject)} <span class="note">${esc(it.snippet)}</span></span>
        <span class="note">${when(it.ts)}</span></div>`).join("") +
      (g.items.length > 5 && !g.open ? `<div class="qm"><span></span><span></span><a href="#" data-more="${gi}">Show all ${g.count}</a><span></span></div>` : "") +
      "</div>").join("");
  selChanged();
}
function selected() {
  return [...document.querySelectorAll("#q-body input[data-ii]:checked")].map((c) => S.quar.senders[+c.dataset.g].items[+c.dataset.ii])
    .map((it) => ({ account: it.account, id: it.id }));
}
function selChanged() {
  const n = selected().length;
  $("#q-archive-sel").disabled = $("#q-delete-sel").disabled = !n;
  $("#q-archive-sel").textContent = `Archive selected${n ? ` (${n})` : ""}`;
  $("#q-delete-sel").textContent = `Delete selected${n ? ` (${n})` : ""}`;
}
async function qact(body, ask) {
  if (!confirm(ask)) return;
  $("#q-result").innerHTML = `<div class="note">Working…</div>`;
  try {
    const r = await api("/api/quarantine", body);
    $("#q-result").innerHTML = `<div class="card">${partlyDone(r)}<ul>` + (r.results.length ? r.results.map((x) => `<li class="${x.ok ? "" : "err"}">${esc(x.email)}: ${esc(x.note)}</li>`).join("")
      : "<li>Nothing to do.</li>") + "</ul></div>";
  } catch (e) { $("#q-result").innerHTML = `<div class="err">${esc(e.message)}</div>`; }
  forgetRecent();
  loadQuarantine();
}
const QVERB = { delete: "Move to Trash", archive: "Archive (remove the label)", release: "Release (back to the inbox, or the archive if it was archived)" };
$("#q-body").onchange = (e) => {
  const g = e.target.dataset.group;
  if (g != null) document.querySelectorAll(`#q-body input[data-g="${g}"][data-ii]`).forEach((c) => { c.checked = e.target.checked; });
  selChanged();
};
$("#q-body").onclick = (e) => {
  const more = e.target.closest("a[data-more]");
  if (more) { e.preventDefault(); S.quar.senders[+more.dataset.more].open = true; return renderQuarantine(); }
  const b = e.target.closest("button[data-qa]");
  if (!b) return;
  const g = S.quar.senders[+b.dataset.g], a = b.dataset.qa;
  qact({ action: a, sender: g.addr }, `${QVERB[a]}: ALL quarantined email from ${g.addr} in every account?` +
    (a === "release" ? " New mail from them will reach the inbox again." : ""));
};
$("#q-refresh").onclick = loadQuarantine;
$("#q-archive-sel").onclick = () => { const it = selected(); qact({ action: "archive", items: it }, `Archive ${it.length} selected email(s)?`); };
$("#q-delete-sel").onclick = () => { const it = selected(); qact({ action: "delete", items: it }, `Move ${it.length} selected email(s) to Trash?`); };
$("#q-archive-all").onclick = () => qact({ action: "archive", all: true }, `Archive ALL ${S.quar?.total || 0} quarantined emails in every account?`);
$("#q-delete-all").onclick = () => qact({ action: "delete", all: true }, `Move ALL ${S.quar?.total || 0} quarantined emails in every account to Trash?`);
