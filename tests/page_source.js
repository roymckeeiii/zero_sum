// The page's scripts (js/*.js, ES modules) as one classic script, for the node tests that run them in a vm sandbox:
// common.js first, main.js (which starts the page) last, the others between. Import lines are dropped and `export`
// taken off; that is enough because at load every module reads only what common.js defines.
"use strict";
const fs = require("fs"), path = require("path");

function source() {
  const dir = path.join(__dirname, "..", "js");
  const rank = (f) => (f === "common.js" ? 0 : f === "main.js" ? 2 : 1);
  const files = fs.readdirSync(dir).filter((f) => f.endsWith(".js")).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  return files.map((f) => fs.readFileSync(path.join(dir, f), "utf8")
    .replace(/^import \{[^}]*\} from "\.\/[\w-]+\.js";\n/gm, "")
    .replace(/^export /gm, "")).join("\n");
}

module.exports = { source };
