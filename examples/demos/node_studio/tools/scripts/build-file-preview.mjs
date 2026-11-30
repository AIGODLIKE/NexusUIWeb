import { copyFile, mkdir, rm } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

// Ownership contract: this build produces only the generated JavaScript and
// CSS assets. The index and third-party notice remain hand-owned in web/.
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outDir = path.resolve(root, "../web");
const assetsDir = path.join(outDir, "assets");
const stagingDir = path.join(root, ".cache/web-build");
const stagingAssetsDir = path.join(stagingDir, "assets");
const scriptName = "node-studio.js";
const styleName = "node-studio.css";

await rm(stagingDir, { recursive: true, force: true });
await mkdir(stagingAssetsDir, { recursive: true });

await build({
  entryPoints: [path.join(root, "src/main.jsx")],
  bundle: true,
  minify: true,
  format: "iife",
  target: ["chrome100"],
  jsx: "automatic",
  outfile: path.join(stagingAssetsDir, scriptName),
  define: {
    "process.env.NODE_ENV": '"production"',
  },
  loader: {
    ".css": "css",
  },
  legalComments: "none",
});

await mkdir(assetsDir, { recursive: true });
await copyFile(path.join(stagingAssetsDir, scriptName), path.join(assetsDir, scriptName));
await copyFile(path.join(stagingAssetsDir, styleName), path.join(assetsDir, styleName));
await rm(stagingDir, { recursive: true, force: true });
