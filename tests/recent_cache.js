// The "20 most recent emails" peek: a failed read is not kept (the next peek asks the server again), and once an
// action moves a sender's mail the next peek reads it afresh instead of showing mail that is gone.
"use strict";
const { load } = require("./dom_sandbox");
const { t: { recent, forgetRecent, qact }, pending, ok, settle } = load(["recent", "forgetRecent", "qact"]);
const fail = (why) => { console.log(`RECENT-CACHE FAIL ${why}`); process.exit(1); };
const bad = { ok: false, status: 502, json: async () => ({ error: "busy" }) };
const reads = () => pending.filter((p) => p.url.startsWith("/api/sender/recent"));
const answer = (res) => { const p = reads()[0]; if (!p) fail("no read was sent"); pending.splice(pending.indexOf(p), 1); p.resolve(res); };
(async () => {
  await settle();
  const first = recent("a@x.com");
  answer(bad);
  try { await first; fail("a failed read resolved"); } catch { /* shown as an error, as before */ }
  const again = recent("a@x.com");
  if (reads().length !== 1) fail("a failed read was kept: the next peek did not ask again");
  answer(ok({ items: [{ id: "m1" }] }));
  if ((await again)[0].id !== "m1") fail("the second read's mail was not shown");
  await recent("a@x.com");
  if (reads().length) fail("a good read was not kept");
  forgetRecent("a@x.com");
  const fresh = recent("a@x.com");
  if (reads().length !== 1) fail("after an action on the sender the old list was shown");
  answer(ok({ items: [] }));
  if ((await fresh).length) fail("moved mail still shown");
  const b = recent("b@x.com"); answer(ok({ items: [{ id: "b1" }] })); await b;
  const q = qact({ action: "delete", ids: [] }, "Delete?");
  const take = (url) => { const p = pending.find((x) => x.url === url); if (!p) fail(`no ${url} call`); pending.splice(pending.indexOf(p), 1); return p; };
  take("/api/quarantine").resolve(ok({ results: [], manual: [] }));
  await q;
  take("/api/quarantine").resolve(ok({ total: 0, shown: 0, label: "Quarantine", senders: [], errors: [] }));
  await settle();
  recent("b@x.com");
  if (reads().length !== 1) fail("after a Quarantine action the old lists were kept");
  console.log("RECENT-CACHE OK");
  process.exit(0);
})();
