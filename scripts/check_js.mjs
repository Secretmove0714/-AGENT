import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const root = path.resolve("static");
let checked = 0;

function walk(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      walk(full);
    } else if (entry.name.endsWith(".js")) {
      const source = fs.readFileSync(full, "utf8");
      new vm.Script(source, { filename: full });
      checked += 1;
    } else if (entry.name.endsWith(".html")) {
      const html = fs.readFileSync(full, "utf8");
      for (const match of html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)) {
        new vm.Script(match[1], { filename: `${full}#inline` });
        checked += 1;
      }
    }
  }
}

walk(root);
console.log(`JavaScript syntax OK: ${checked} script block(s)`);
