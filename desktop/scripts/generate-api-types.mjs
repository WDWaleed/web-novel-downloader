import { execFileSync } from "node:child_process";
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import openapiTS, { astToString } from "openapi-typescript";

const desktopRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const repositoryRoot = resolve(desktopRoot, "..");
const outputPath = resolve(desktopRoot, "src", "api", "schema.d.ts");
const python =
  process.env.WNDOWNLOADER_PYTHON ??
  (process.platform === "win32"
    ? resolve(repositoryRoot, ".venv", "Scripts", "python.exe")
    : resolve(repositoryRoot, ".venv", "bin", "python"));

const temporaryDirectory = mkdtempSync(
  join(tmpdir(), "wndownloader-openapi-"),
);
const schemaPath = join(temporaryDirectory, "openapi.json");

try {
  execFileSync(
    python,
    [resolve(repositoryRoot, "scripts", "export_openapi.py"), schemaPath],
    { cwd: repositoryRoot, stdio: "inherit" },
  );

  const schema = JSON.parse(readFileSync(schemaPath, "utf8"));
  const ast = await openapiTS(schema, { alphabetize: true });
  const contents = astToString(ast);
  mkdirSync(dirname(outputPath), { recursive: true });
  writeFileSync(
    outputPath,
    contents.endsWith("\n") ? contents : `${contents}\n`,
    "utf8",
  );
  console.log(`generated ${outputPath}`);
} finally {
  rmSync(temporaryDirectory, { recursive: true, force: true });
}
