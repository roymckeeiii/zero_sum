// Escape closes a <dialog> without setting returnValue, so it keeps the last dialog's "ok". The Cleanup dialogs reset
// it before opening: a Delete dismissed with Escape after a confirmed Block must send nothing.
"use strict";
const { load } = require("./dom_sandbox");
const { t: { askDialog }, el, pending, settle, tick } = load(["askDialog"]);
const fail = (why) => { console.log(`DIALOG-CANCEL FAIL ${why}`); process.exit(1); };
const s = (addr) => ({ addr, name: addr, accounts: [{ id: "A" }] });
(async () => {
  await settle();
  const d = el("#dlg");
  d.showModal = () => {};
  const first = askDialog("block", s("news@shop.example"), null);
  d.returnValue = "ok"; d.onclose();                      // Confirm pressed
  if (!(await first)) fail("a confirmed dialog resolved as cancelled");
  const second = askDialog("delete", s("friend@family.example"), null);
  d.onclose();                                            // Escape: returnValue left as it was
  if ((await second) !== null) fail("Escape on a later dialog resolved as ok");

  const p = el("#dlg-protect");
  p.showModal = () => {};
  p.returnValue = "ok";                                   // left from an earlier confirmed bulk protect
  pending.splice(0);
  const run = el("#c-protect-many").onclick();
  el("#dlg-protect-text").value = "a@x.com";
  p.onclose();                                            // Escape
  await run; await tick();
  if (pending.some((x) => x.url === "/api/protect/bulk")) fail("Escape on bulk protect still protected the senders");
  console.log("DIALOG-CANCEL OK");
  process.exit(0);
})().catch((e) => { console.log("DIALOG-CANCEL ERROR " + e.stack); process.exit(2); });
