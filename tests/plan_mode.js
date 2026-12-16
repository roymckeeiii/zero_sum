// The AI-mode plan card draws no word-group rows, so reading the card back in AI mode must keep the plan's groups:
// switching a plan to "AI sorts each email" and back used to leave it with none.
"use strict";
const { load } = require("./dom_sandbox");
const { t: { readCard, S }, el, settle } = load(["readCard", "S"]);
const fail = (why) => { console.log(`PLAN-MODE FAIL ${why}`); process.exit(1); };
(async () => {
  await settle();
  const groups = [{ label: "Orders", words: ["order", "receipt"], action: "keep" }];
  S.plans = [{ addr: "news@shop.example", status: "new", mode: "ai", keep_rule: "", default: "quarantine", groups }];
  const card = el('#ai-body .plan[data-i="0"]');
  card.querySelectorAll = () => [];                       // what the AI-mode card draws: no group rows
  readCard(0);
  if (JSON.stringify(S.plans[0].groups) !== JSON.stringify(groups)) fail(`AI mode lost the groups: ${JSON.stringify(S.plans[0].groups)}`);
  S.plans[0].mode = "words";                              // word mode still reads the edited rows
  const v = (value) => ({ value });
  card.querySelectorAll = (sel) => (sel === ".g[data-gi]" ? [{ querySelector: (q) =>
    (q.includes("label") ? v(" Receipts ") : q.includes("words") ? v("receipt, invoice") : v("archive")) }] : []);
  readCard(0);
  if (JSON.stringify(S.plans[0].groups) !== JSON.stringify([{ label: "Receipts", words: ["receipt", "invoice"], action: "archive" }]))
    fail(`word mode did not read the rows: ${JSON.stringify(S.plans[0].groups)}`);
  console.log("PLAN-MODE OK");
  process.exit(0);
})().catch((e) => { console.log("PLAN-MODE ERROR " + e.stack); process.exit(2); });
