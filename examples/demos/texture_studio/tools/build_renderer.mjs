import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const scriptPath = fileURLToPath(import.meta.url);
const demoRoot = path.resolve(path.dirname(scriptPath), '..');
const repoRoot = path.resolve(demoRoot, '..', '..', '..');
const entryPoint = path.join(demoRoot, 'web/js/renderer3d.js');
const bundlePath = path.join(demoRoot, 'web/js/renderer3d.bundle.js');
const resourceKitSourcePath = path.join(repoRoot, 'nexus_web/websdk/nexus-resource-kit.js');
const resourceKitBundlePath = path.join(demoRoot, 'web/vendor/nexus-resource-kit.js');
const checkOnly = process.argv.includes('--check');

function comparableText(value) {
  return value.replace(/\r\n?/g, '\n');
}

const result = await build({
  absWorkingDir: repoRoot,
  entryPoints: [entryPoint],
  bundle: true,
  format: 'iife',
  platform: 'browser',
  target: 'es2020',
  outfile: bundlePath,
  write: false,
  legalComments: 'eof',
  logLevel: 'silent'
});

const output = result.outputFiles.find((file) => file.path === bundlePath) ?? result.outputFiles[0];
if (!output) {
  throw new Error('Texture Studio renderer bundle output was not produced.');
}

const bundled = output.text;
const resourceKit = await readFile(resourceKitSourcePath, 'utf8');

if (checkOnly) {
  const currentBundle = await readFile(bundlePath, 'utf8');
  const currentResourceKit = await readFile(resourceKitBundlePath, 'utf8');
  const stale = [];
  if (comparableText(currentBundle) !== comparableText(bundled)) {
    stale.push('renderer bundle');
  }
  if (comparableText(currentResourceKit) !== comparableText(resourceKit)) {
    stale.push('resource kit copy');
  }
  if (stale.length > 0) {
    console.error(
      `Texture Studio generated files are stale: ${stale.join(', ')}. ` +
        'Run `python examples/build_web_demos.py texture_studio` with the repository Python environment.'
    );
    process.exit(1);
  }
  console.log('Texture Studio generated files are up to date.');
} else {
  await writeFile(bundlePath, bundled, 'utf8');
  await writeFile(resourceKitBundlePath, resourceKit, 'utf8');
  console.log(`Built ${path.relative(repoRoot, bundlePath)}`);
  console.log(`Synced ${path.relative(repoRoot, resourceKitBundlePath)}`);
}
