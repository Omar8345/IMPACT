import { execFileSync } from "node:child_process";
import { mkdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const vendor = join(root, "vendor", "git");
const python = process.env.PYTHON || "python3";

rmSync(vendor, { recursive: true, force: true });
mkdirSync(vendor, { recursive: true });
execFileSync(python, [
  "-m", "pip", "install", "--disable-pip-version-check", "--no-deps",
  "--target", vendor, "astral-dev-toolchain-git==2.56.1",
], { cwd: root, stdio: "inherit" });
execFileSync(process.execPath, [join(root, "web", "build.mjs")], {
  cwd: root,
  stdio: "inherit",
});
