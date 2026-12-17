import { $, api, S } from "./common.js";
import { loadAccounts, loadList } from "./inbox.js";
import { loadSenders } from "./cleanup.js";
import { loadPlans } from "./ai.js";
import { loadQuarantine } from "./quarantine.js";
import { loadAnalytics } from "./analytics.js";
import { loadRules } from "./rules.js";

/* ------------------------------------------------------------------ tabs */
const loaded = {};
$("#tabs").onclick = (e) => {
  const b = e.target.closest("button[data-tab]");
  if (!b) return;
  S.tab = b.dataset.tab;
  document.querySelectorAll("#tabs button").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-current", x === b ? "page" : "false"); });
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("on", v.id === `v-${S.tab}`));
  if (!loaded[S.tab]) { loaded[S.tab] = true; ({ cleanup: loadSenders, ai: loadPlans, quarantine: loadQuarantine, analytics: loadAnalytics, rules: loadRules })[S.tab]?.(); }
};


api("/api/config").then((c) => { S.izUrl = c.inboxZeroUrl; S.ai = !!c.ai; if (c.inboxZeroUrl) { const a = $("#iz-link"); a.href = c.inboxZeroUrl; a.hidden = false; } }).catch(() => {});
loadAccounts().then(() => loadList());
api("/api/quarantine/count").then((d) => { $("#q-count").textContent = d.total || ""; }).catch(() => {});   // the badge only: one label read per account
// every 2 minutes: account counts, and the list unless Load more was used (reloading would drop those pages and the
// selection in them; r, a new search or another account starts from page one again)
setInterval(() => { if (!document.hidden && S.tab === "inbox") { loadAccounts(); if (!S.paged) loadList(true); } }, 120000);
