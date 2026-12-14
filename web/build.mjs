// Copies the static site into the Vercel output directory.
import { cpSync, existsSync, mkdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const web = dirname(fileURLToPath(import.meta.url));
const dist = join(web, "dist");
rmSync(dist, { recursive: true, force: true });
mkdirSync(dist);
for (const file of [
  "index.html", "analysis.html", "app.js", "analysis.js", "theme.js", "fx.js", "extras.js",
  "styles.css", "favicon.svg",
]) {
  cpSync(join(web, file), join(dist, file));
}
const saved = join(web, "saved");
if (existsSync(saved)) cpSync(saved, join(dist, "saved"), { recursive: true });
console.log(`Built ${dist}`);
