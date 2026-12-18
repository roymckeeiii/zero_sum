import { $, acctChip, api, esc, fmt, partlyDone, S } from "./common.js";
import { forgetRecent, LOOSE, recent, recentList, stepText, subjectHas } from "./cleanup.js";

/* ------------------------------------------------------------------ AI cleanup */
const GACT = { keep: "Keep & star", archive: "Archive", quarantine: "Quarantine", delete: "Delete" };
// AI sort preview: the rule's verdict on each email. One with no verdict was sent by someone else (Gmail's from:
// search also finds mail whose display name names this sender): the sort leaves it alone, and so does the preview.
const aiTag = (verdicts, dflt) => (it) => !Object.prototype.hasOwnProperty.call(verdicts, it.id)
  ? { action: "keep", text: "another sender: left alone" }
  : verdicts[it.id] ? { action: "keep", text: "keep" } : { action: dflt, text: GACT[dflt] };
const gactSel = (v, attrs) => `<select ${attrs}>${Object.entries(GACT).map(([k, l]) => `<option value="${k}" ${k === v ? "selected" : ""}>${l}</option>`).join("")}</select>`;
function classify(subject, plan) {  // first group whose words appear in the subject wins, else the default
  const gi = plan.groups.findIndex((g) => subjectHas(g.words, subject));
  return gi >= 0 ? { action: plan.groups[gi].action, text: `${plan.groups[gi].label || "group " + (gi + 1)} → ${GACT[plan.groups[gi].action]}` }
    : { action: plan.default, text: `other → ${GACT[plan.default]}` };
}
let pollT;
async function loadProgress() {
  let g;
  try { g = await api("/api/ai/progress"); } catch (e) { $("#ai-progress").innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  const pct = (a, b) => (b ? Math.min(100, Math.round((100 * a) / b)) : 0);
  // a mailbox size Gmail did not give is "unknown", not 0 (which read as "120 of 0 (0%)")
  const of = (a, b) => b == null ? `${fmt(a)} of unknown` : `${fmt(a)} of ${fmt(b)} (${pct(a, b)}%)`;
  $("#ai-progress").innerHTML = `<div class="ph" style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap">
      <h3 style="margin:0">Working through your whole history</h3>
      <label${g.ai ? "" : ' title="AI is not configured on this server"'}><input type="checkbox" id="ai-bg" ${g.background ? "checked" : ""}
        ${g.ai ? "" : "disabled"}> Analyze senders in the background</label></div>
    <p class="note">Zero Sum reads your mail a little at a time (every 15 minutes, within Gmail's limits) and plans senders as their
      history comes in, biggest first. Nothing is changed until you apply a plan.</p>
    <div class="prog-grid"><div title="Gmail's total also counts sent mail, drafts and chats, which are not collected">Mail history collected: <b>${of(g.collected, g.mailboxTotal).replace(" of", "</b> of")}
      <div class="meter"><div style="width:${pct(g.collected, g.mailboxTotal)}%"></div></div></div>
    <div>Senders analyzed: <b>${fmt(g.planned)}</b> of ${fmt(g.senders)} with ${"5+"} emails (${pct(g.planned, g.senders)}%)
      <div class="meter"><div style="width:${pct(g.planned, g.senders)}%"></div></div></div></div>
    <details><summary class="note">Per account · AI calls today: ${fmt(g.callsToday)} of ${fmt(g.callCap)}</summary>
      ${g.accounts.map((a) => `<div class="note">${esc(a.email)}: ${of(a.collected, a.total)}</div>`).join("")}
      <div class="note">Gmail's totals also count sent mail, drafts and chats, which are not collected, so this rarely reaches 100%.</div></details>`;
  $("#ai-bg").onchange = (e) => api("/api/ai/background", { on: e.target.checked }).catch((err) => alert(err.message));
}
export async function loadPlans() {
  loadProgress();
  let d;
  try { d = await api("/api/ai/plans"); S.sorting = await api("/api/ai/sorting"); } catch (e) { $("#ai-body").innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  S.plans = d.plans;
  if (Object.values(S.sorting).some((x) => x.status === "sorting")) { clearTimeout(S.sortT); S.sortT = setTimeout(loadPlans, 8000); }
  const r = d.running;
  $("#ai-status").textContent = !d.ai ? "AI is not configured on this server." : r.busy ? `Analyzing senders… ${r.done}/${r.total}`
    : `${d.plans.filter((p) => OPEN_PLAN.has(p.status)).length} plan(s) to review.` + (r.error ? ` Last error: ${r.error}` : "");
  $("#ai-run").disabled = !d.ai || r.busy;
  clearTimeout(pollT);
  if (r.busy) pollT = setTimeout(loadPlans, 5000);
  const open = new Set([...document.querySelectorAll("#ai-body .plan[data-open]")].map((x) => x.dataset.addr));
  $("#ai-body").innerHTML = d.plans.length ? d.plans.map((p, i) => planCard(p, i)).join("")
    : !d.ai ? `<div class="empty">No plans yet. AI is not configured on this server: set OPENROUTER_API_KEY (see the README)
       to use AI Cleanup.</div>`
    : `<div class="empty">No plans yet. Click "✨ Analyze now": the AI reads each sender's recent subjects and proposes
       which emails to keep and which to clear. Nothing changes until you apply a plan.</div>`;
  d.plans.forEach((p, i) => { if (open.has(p.addr)) showPreview(i); });
}
const OPEN_PLAN = new Set(["new", "partial"]);
function planCard(p, i) {
  // "partial": applied, but some mail was left for another run: it keeps its editor and Apply button
  const done = !OPEN_PLAN.has(p.status), ai = (p.mode || "words") === "ai", srt = (S.sorting || {})[p.addr];
  const sampleCounts = {};
  (p.subjects || []).forEach((x) => { const c = classify(x.subject, p); sampleCounts[c.text] = (sampleCounts[c.text] || 0) + x.count; });
  return `<div class="card plan ${done ? "done" : ""}" data-i="${i}" data-addr="${esc(p.addr)}">
    <div class="ph"><div><b>${esc(p.addr)}</b> <span class="note">· ${fmt(p.count)} emails · ${p.accounts.map((a) => acctChip(a.id, a.email)).join("")}</span>
      ${done ? `<span class="chip">${esc(p.status)}</span>` : p.status === "partial" ? `<span class="chip partial" title="Its Gmail filters are active. Apply again to continue; Re-analyze keeps them until the new plan is applied; Stop here keeps what was done.">partly applied: filters active, apply again to continue</span>` : ""}<div class="note">${esc(p.reason || "")}</div>
      ${srt ? `<div class="note">AI sort ${esc(srt.status)}: ${fmt(srt.done)}/${fmt(srt.total)} checked, ${fmt(srt.kept)} kept; the rest → ${GACT[srt.action]}.
        Rule: <i>${esc(srt.rule)}</i> <button data-pa="stop" data-i="${i}">Stop AI sort</button></div>` : ""}</div>
      <div class="grp">${done ? `<button data-pa="undo" data-i="${i}">Review again</button>` : `<button data-pa="skip" data-i="${i}"${p.status === "partial" ? ` title="Leave it partly applied: its Gmail filters stay (Keep or Reset on the sender removes them)">Stop here` : ">Skip"}</button>
        <button data-pa="redo" data-i="${i}">Re-analyze</button><button data-pa="apply" data-i="${i}" class="primary">Apply plan</button>`}</div></div>
    ${done ? "" : `<div class="mode"><button data-pa="mode-words" data-i="${i}" class="${ai ? "" : "on"}">Word groups</button><button
        data-pa="mode-ai" data-i="${i}" class="${ai ? "on" : ""}">AI sorts each email</button>
      <span class="note">${ai ? "For senders whose good and bad mail can't be told apart by words: the AI reads every email's subject and preview, now and as new mail arrives."
        : "Gmail filters by subject words: instant and free."}</span></div>` +
    (ai ? `<div class="groups"><label class="rule">Keep emails like this (plain English, edit freely)
        <textarea data-f="rule" rows="2" placeholder="e.g. keep travel articles, guides and trip ideas; sales, deals and booking promos are junk">${esc(p.keep_rule || "")}</textarea></label>
      <div class="g"><span class="gl note">Emails the rule doesn't keep</span><span class="gw note">judged one by one by the AI</span>
        ${gactSel(p.default, 'data-f="default" aria-label="What happens to everything else"')}<span></span></div></div>
      <details data-i="${i}"><summary>Preview the 20 most recent emails, tagged by the AI with this rule</summary><div class="pv"></div></details>` :
    `<div class="groups">${p.groups.map((g, gi) => `<div class="g" data-gi="${gi}">
        <input data-f="label" value="${esc(g.label)}" placeholder="Name" class="gl" aria-label="Group name">
        <input data-f="words" value="${esc(g.words.join(", "))}" placeholder="subject words, comma-separated" class="gw" aria-label="Subject words, comma-separated">
        ${gactSel(g.action, `data-f="action" aria-label="${esc(`What happens to ${g.label || "this group"}`)}"`)}<button data-pa="del-g" data-i="${i}" data-gi="${gi}" title="Remove group">×</button></div>`).join("")}
      <div class="g"><span class="gl note">Everything else</span><span class="gw note">mail that matches no group above</span>
        ${gactSel(p.default, 'data-f="default" aria-label="What happens to everything else"')}<span></span></div>
      <button data-pa="add-g" data-i="${i}">+ Add group</button>
      <span class="note">In the sample of ${esc(p.sampled)}: ${Object.entries(sampleCounts).map(([k, n]) => `${esc(k)}: ${n}`).join(" · ")}</span></div>
      <details data-i="${i}"><summary>Preview the 20 most recent emails and what each would get</summary><div class="pv"></div></details>`)}</div>`;
}
function readCard(i) {  // editor state back into S.plans[i]
  const card = document.querySelector(`#ai-body .plan[data-i="${i}"]`), p = S.plans[i];
  if (!card || !OPEN_PLAN.has(p.status)) return p;
  const rule = card.querySelector('[data-f="rule"]');
  if (rule) { if (rule.value !== p.keep_rule) p._verdicts = null; p.keep_rule = rule.value; }
  // the AI-mode card draws no group rows: read them only in word mode, or a switch to AI and back loses every group
  if ((p.mode || "words") === "words") {
    p.groups = [...card.querySelectorAll(".g[data-gi]")].map((g) => ({ label: g.querySelector('[data-f="label"]').value.trim(),
      words: g.querySelector('[data-f="words"]').value.split(",").map((w) => w.trim()).filter(Boolean), action: g.querySelector('[data-f="action"]').value }));
  }
  p.default = card.querySelector('[data-f="default"]').value;
  return p;
}
async function showPreview(i) {
  const card = document.querySelector(`#ai-body .plan[data-i="${i}"]`);
  const det = card?.querySelector("details");
  if (!det) return;
  det.open = true; card.dataset.open = "1";
  const pv = det.querySelector(".pv"), p = readCard(i);
  pv.innerHTML = `<div class="note">Loading…</div>`;
  try {
    const items = await recent(p.addr);
    if ((p.mode || "words") === "ai") {
      const ck = `${p.addr}\n${p.keep_rule}`;  // one AI call per sender + rule, kept across re-renders
      if (!p._verdicts) p._verdicts = (S.tagCache ||= {})[ck];
      if (!p._verdicts) {
        pv.innerHTML = `<div class="note">The AI is reading the 20 emails…</div>`;
        p._verdicts = S.tagCache[ck] = (await api("/api/ai/classify", { addr: p.addr, rule: p.keep_rule })).verdicts;
      }
      pv.innerHTML = `<div class="note">Tagged with the rule above. Changed the rule? <a href="#" data-retag="${i}">Tag again</a></div>` +
        recentList(items, aiTag(p._verdicts, p.default));
    } else pv.innerHTML = recentList(items, (it) => classify(it.subject, p));
  } catch (e) { pv.innerHTML = `<div class="err">${esc(e.message)}</div>`; }
}
$("#ai-body").addEventListener("toggle", (e) => { const det = e.target; if (det.tagName === "DETAILS" && det.open) showPreview(+det.dataset.i);
  else if (det.tagName === "DETAILS") delete det.closest(".plan").dataset.open; }, true);
$("#ai-body").oninput = (e) => {  // live: re-tag the preview as the plan is edited (AI mode re-tags on request)
  const card = e.target.closest(".plan"); if (!card) return;
  const i = +card.dataset.i, p = readCard(i);
  if ((p.mode || "words") === "words" && card.querySelector("details")?.open) showPreview(i);
};
$("#ai-body").onchange = $("#ai-body").oninput;
$("#ai-body").onclick = async (e) => {
  const rt = e.target.closest("a[data-retag]");
  if (rt) { e.preventDefault(); const p = readCard(+rt.dataset.retag); p._verdicts = null; delete (S.tagCache || {})[`${p.addr}\n${p.keep_rule}`];
    return showPreview(+rt.dataset.retag); }
  const b = e.target.closest("button[data-pa]"); if (!b) return;
  const i = +b.dataset.i, p = readCard(i), a = b.dataset.pa;
  if (a === "mode-words" || a === "mode-ai") { p.mode = a === "mode-ai" ? "ai" : "words"; return loadPlansRender(); }
  if (a === "stop") { if (confirm(`Stop AI-sorting new mail from ${p.addr}? Mail already sorted stays where it is.`))
    await api("/api/ai/stop-sort", { addr: p.addr }).catch((err) => alert(err.message)); return loadPlans(); }
  if (a === "add-g") { p.groups.push({ label: "", words: [], action: "keep" }); return loadPlansRender(); }
  if (a === "del-g") { p.groups.splice(+b.dataset.gi, 1); return loadPlansRender(); }
  if (a === "skip" || a === "undo") {
    const r = await api("/api/ai/skip", { addr: p.addr, undo: a === "undo" }).catch(() => ({}));
    if (r.note) alert(`${p.addr}: ${r.note}`);
    return loadPlans();
  }
  if (a === "redo") { await api("/api/ai/analyze", { addr: p.addr }).catch((err) => alert(err.message)); return loadPlans(); }
  if (a === "apply") {
    const isAi = (p.mode || "words") === "ai";
    if (isAi && !p.keep_rule.trim()) return alert("Write which emails to keep first.");
    const lines = isAi ? [`• keep: ${p.keep_rule}`, `• everything else → ${GACT[p.default]}`]
      : p.groups.map((g) => `• subject has ${g.words.join(" / ")} → ${GACT[g.action]}`).concat([`• everything else → ${GACT[p.default]}`]);
    let counted = "";
    if (!isAi) {  // the real numbers, from the same searches the plan runs
      try {
        const r = await api("/api/sender/preview", { addr: p.addr, groups: p.groups, default: p.default });
        counted = "\n\nIn Gmail right now:\n" + (r.steps.length ? r.steps.map((st) => `• ${st.what} → ${GACT[st.action]}: ${stepText(st)}`).join("\n")
          : "• no existing mail changes");
      } catch (err) { counted = `\n\n(Could not count what this will touch: ${err.message})`; }
    }
    if (!confirm(isAi ? `AI-sort mail from ${p.addr} in ${p.accounts.length} account(s)? The AI judges every existing email (every folder, every year; runs in the background) and each new one every 15 minutes:\n\n${lines.join("\n")}`
      : `Apply this plan to ${p.addr} in ${p.accounts.length} account(s)? It sorts existing mail (every folder, every year) and adds Gmail filters for future mail:\n\n${lines.join("\n")}${counted}${LOOSE}`)) return;
    b.disabled = true; b.textContent = "Applying…";
    try {
      const r = await api("/api/ai/apply", { addr: p.addr, groups: isAi ? [] : p.groups, default: p.default, mode: p.mode || "words", rule: p.keep_rule || "" });
      $("#ai-result").innerHTML = `<div class="card"><b>Applied: ${esc(p.addr)}</b>${partlyDone(r)}<ul>` + r.results.map((x) => `<li class="${x.ok ? "" : "err"}">${esc(x.email)}: ${esc(x.note)}</li>`).join("") + "</ul></div>";
    } catch (err) { $("#ai-result").innerHTML = `<div class="err">${esc(err.message)}</div>`; }
    forgetRecent(p.addr);
    loadPlans();
  }
};
function loadPlansRender() { const open = new Set([...document.querySelectorAll("#ai-body .plan[data-open]")].map((x) => x.dataset.addr));
  $("#ai-body").innerHTML = S.plans.map((p, i) => planCard(p, i)).join(""); S.plans.forEach((p, i) => { if (open.has(p.addr)) showPreview(i); }); }
$("#ai-run").onclick = async () => {
  try { const r = await api("/api/ai/analyze", { limit: +$("#ai-limit").value }); if (r.started === false) alert("An analysis is already running."); }
  catch (err) { alert(err.message); }
  loadPlans();
};
