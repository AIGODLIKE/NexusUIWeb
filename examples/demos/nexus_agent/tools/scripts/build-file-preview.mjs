import { copyFile, mkdir, rm } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

// Ownership contract: this build produces only assets/app.js and app.css.
// The index and startup layer remain hand-owned under the sibling web folder.
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outDir = path.resolve(root, "../web");
const assetsDir = path.join(outDir, "assets");
const stagingDir = path.join(root, ".cache/web-build");
const stagingAssetsDir = path.join(stagingDir, "assets");

await rm(stagingDir, { recursive: true, force: true });
await mkdir(stagingAssetsDir, { recursive: true });

await build({
  entryPoints: [path.join(root, "src/main.jsx")],
  bundle: true,
  minify: true,
  format: "iife",
  globalName: "NexusAgentDemo",
  outfile: path.join(stagingAssetsDir, "app.js"),
  define: {
    "process.env.NODE_ENV": '"production"',
  },
  loader: {
    ".css": "css",
    ".svg": "file",
    ".png": "file",
    ".jpg": "file",
    ".jpeg": "file",
    ".gif": "file",
    ".webp": "file",
    ".woff": "file",
    ".woff2": "file",
    ".ttf": "file",
  },
});

await mkdir(assetsDir, { recursive: true });
await copyFile(path.join(stagingAssetsDir, "app.js"), path.join(assetsDir, "app.js"));
await copyFile(path.join(stagingAssetsDir, "app.css"), path.join(assetsDir, "app.css"));
await rm(stagingDir, { recursive: true, force: true });
