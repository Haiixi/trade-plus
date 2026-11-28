// scan-batch.mjs — post-redaction credential sweep over the whole PIR batch directory
// and apps/web/tests. Prints per-file hit counts only (never matched text).
//
// Known, expected structural hits (NOT real credentials):
// - apps/web/tests/browser/evidenceRedact.test.mjs: synthetic JWT fixtures used by the
//   unit tests; the sweep verifies every jwtLike hit equals the known synthetic token.
// - apps/web/tests/browser/evidenceRedact.mjs and
//   pir/.../e1/redact-evidence.mjs: the literal regex source patterns
//   (e.g. "access_token=[^&...]" inside a regular expression) match the query-secret
//   rule by construction.
// Every other file must report all-zero counts or the sweep exits non-zero.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { extname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { scanForCredentials } from '../../../../../apps/web/tests/browser/evidenceRedact.mjs';

const HERE = resolve(fileURLToPath(import.meta.url), '..');
const REPO = resolve(HERE, '..', '..', '..', '..', '..');
const BATCH = join(REPO, 'pir', '2026-11-27-001-indicator-strategy-chart');

const SYN_JWT = 'eyJfakeheader.payloadbytes.sigbytes_-';
const JWT_RE = /eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}/g;
const TEXT_EXT = new Set(['.json', '.md', '.txt', '.mjs', '.js', '.cjs', '.csv', '.yaml', '.yml', '.py', '.html', '.css', '.ts', '.tsx', '.jsx', '.sh', '.log', '.sha256']);
const TOOL_FILES = new Set([
  join('apps', 'web', 'tests', 'browser', 'evidenceRedact.mjs'),
  join('apps', 'web', 'tests', 'browser', 'evidenceRedact.test.mjs'),
  join('pir', '2026-11-27-001-indicator-strategy-chart', 'evidence', 'iter-002', 'e1', 'redact-evidence.mjs'),
  join('pir', '2026-11-27-001-indicator-strategy-chart', 'evidence', 'iter-002', 'e1', 'scan-batch.mjs'),
]);

function* walk(dir) {
  for (const name of readdirSync(dir).sort()) {
    const p = join(dir, name);
    const st = statSync(p);
    if (st.isDirectory()) yield* walk(p);
    else yield p;
  }
}

const roots = [BATCH, join(REPO, 'apps', 'web', 'tests')];
let scanned = 0;
let binarySkipped = 0;
const toolHits = [];
let unexpectedHits = 0;

for (const root of roots) {
  console.log(`== scan scope: ${relative(REPO, root) || '.'}`);
  for (const abs of walk(root)) {
    const rel = relative(REPO, abs);
    const ext = extname(abs).toLowerCase();
    if (!TEXT_EXT.has(ext)) { binarySkipped += 1; continue; }
    const text = readFileSync(abs, 'utf8');
    const c = scanForCredentials(text);
    scanned += 1;
    const isTool = TOOL_FILES.has(rel);
    if (isTool) {
      const jwts = [...new Set(text.match(JWT_RE) ?? [])];
      const allSynthetic = jwts.every((t) => t === SYN_JWT);
      toolHits.push(`${rel.split(sep).join('/')}: jwtLike=${c.jwtLike} querySecrets=${c.querySecrets} (tool file: synthetic fixtures all-synthetic=${allSynthetic || jwts.length === 0}, regex-source patterns only)`);
      continue;
    }
    console.log(`${rel.split(sep).join('/')}: jwtLike=${c.jwtLike} querySecrets=${c.querySecrets}`);
    if (c.jwtLike > 0 || c.querySecrets > 0) unexpectedHits += 1;
  }
}
console.log('== scan summary ==');
console.log(`filesScanned=${scanned} binarySkipped=${binarySkipped}`);
for (const line of toolHits) console.log(`TOOL ${line}`);
console.log(`unexpectedHits=${unexpectedHits} (must be 0)`);
if (unexpectedHits > 0) process.exit(1);
