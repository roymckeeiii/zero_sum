// The "AI suggest" dialog marks the sample subjects the typed keep words would keep. Each line reads "12× Subject";
// a number keep word must be matched against the subject only, not the count in front of it.
"use strict";
const { load } = require("./dom_sandbox");
const { t: { askDialog }, el, settle } = load(["askDialog"]);
const fail = (why) => { console.log(`SUGGEST-PREVIEW FAIL ${why}`); process.exit(1); };
(async () => {
  await settle();
  const d = el("#dlg");
  d.showModal = () => {};
  const ai = { action: "delete", keep_words: [], reason: "", sampled: 15, model: "m",
    subjects: [{ count: 12, subject: "Your weekly deals", kept: false }, { count: 3, subject: "Order 12 shipped", kept: false }] };
  askDialog("delete", { addr: "deals@shop.example", name: "Deals", accounts: [{ id: "A" }] }, ai);
  const html = el("#dlg-ai").innerHTML;
  if (!html.includes('data-s="Your weekly deals"')) fail("the sample lines do not carry their subject");
  const li = (text, subject) => ({ textContent: text, dataset: { s: subject }, classList: { toggle(c, on) { this.kept = on; } } });
  const rows = [li("12× Your weekly deals", "Your weekly deals"), li("3× Order 12 shipped", "Order 12 shipped")];
  d.querySelectorAll = () => rows;
  el("#dlg-keep").value = "12";
  el("#dlg-keep").oninput();
  if (rows[0].classList.kept !== false) fail("the count in front of a subject was matched as a keep word");
  if (rows[1].classList.kept !== true) fail("a keep word in the subject was not shown as kept");
  console.log("SUGGEST-PREVIEW OK");
  process.exit(0);
})().catch((e) => { console.log("SUGGEST-PREVIEW ERROR " + e.stack); process.exit(2); });
