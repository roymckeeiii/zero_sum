"use strict";
export const $ = (s, el = document) => el.querySelector(s);
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
export const fmt = (n) => (n == null ? "–" : Number(n).toLocaleString());
export const S = { tab: "inbox", account: "", limit: 30, items: [], sel: -1, accounts: [], imagesFor: null, slot: {} };

export async function api(path, body) {
  let r;
  try {
    r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "zero-sum" },
      body: JSON.stringify(body) } : {});
  } catch {  // never reached the app: offline, or an expired sign-in redirected to the login page
    throw new Error("Could not reach Zero Sum. Reload the page (your sign-in may have expired).");
  }
  const d = await r.json().catch(() => null);
  if (!d && body && (r.status >= 500 || r.status === 408)) {  // the proxy gave up waiting (524, 504), not the app
    throw new Error(`No answer in time (HTTP ${r.status}). The action may still be running: wait a minute, then check ` +
      "Cleanup > Undo a bulk action before trying again.");
  }
  if (!r.ok) throw new Error(d?.error || `HTTP ${r.status}`);
  return d ?? { error: `HTTP ${r.status}` };
}
/* a bulk action that left messages for another run (BULK_LOOKUPS) says so above its per-account notes */
export const partlyDone = (r) => r.partial ? `<p class="err"><b>Partly done: run it again to continue.</b> Some messages' senders could not be looked up in one go and were left alone.</p>` : "";

/* account colors: fixed categorical order by account (sorted by email), never by rank; past 8 -> neutral */
export function slotOf(id) { const i = S.slot[id]; return i == null || i >= 8 ? "var(--s9)" : `var(--s${i + 1})`; }
export function setSlots(accs) { S.slot = {}; [...accs].sort((a, b) => a.email.localeCompare(b.email)).forEach((a, i) => { S.slot[a.id] = i; }); }
export const short = (email) => email.split("@")[0];
export const acctChip = (id, email) => `<span class="chip"><span class="dot" style="background:${slotOf(id)}"></span>${esc(short(email))}</span>`;

// A server timestamp (ISO 8601 with its offset) as "YYYY-MM-DD HH:MM" on this browser's clock: the server's own
// text is in the database's time zone, often UTC, which is not when it happened for the person reading the list.
export function stamp(iso) {
  const d = new Date(iso), p = (n) => String(n).padStart(2, "0");
  if (!iso || isNaN(d)) return iso || "";
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
export function when(ts) {
  const d = new Date(ts * 1000), now = new Date();
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (now - d < 6 * 864e5) return d.toLocaleDateString([], { weekday: "short" });
  return d.toLocaleDateString([], { month: "short", day: "numeric", year: d.getFullYear() === now.getFullYear() ? undefined : "numeric" });
}

const tip = $("#tip");
export function showTip(e, html) { tip.innerHTML = html; tip.style.display = "block";
  const x = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8), y = Math.min(e.clientY + 14, innerHeight - tip.offsetHeight - 8);
  tip.style.left = `${x}px`; tip.style.top = `${y}px`; }
export function hideTip() { tip.style.display = "none"; }
