import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "..", "..");
const venvPython =
  process.platform === "win32"
    ? resolve(root, ".venv", "Scripts", "python.exe")
    : resolve(root, ".venv", "bin", "python");
const candidates = [
  process.env.WNDOWNLOADER_PYTHON,
  venvPython,
  process.platform === "win32" ? "py" : "python3",
  "python",
].filter(Boolean);

const python = candidates.find((candidate) =>
  candidate.includes("/") || candidate.includes("\\") ? existsSync(candidate) : true,
);
const args =
  python === "py"
    ? ["-3", "scripts/sync_version.py", "--check"]
    : ["scripts/sync_version.py", "--check"];
const result = spawnSync(python ?? "python", args, { cwd: root, stdio: "inherit" });
if (result.error) {
  console.error(`version check could not run: ${result.error.message}`);
  process.exit(1);
}
process.exit(result.status ?? 1);
