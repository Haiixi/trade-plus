// redact-evidence.mjs — in-place targeted redaction of the three evidence JSON files
// leaked by the r2 E2E runs (login JWT in $.wsConnections[*].url, plus 2 Vite HMR
// ?token= connections).
//
// Safety design:
// - Never prints or logs any matched URL/token text; prints digests, counts, JSON paths
//   and line numbers only.
// - Runs only when the file is in a KNOWN dirty state (sha256 pinned) or already clean
//   (all counts zero); otherwise aborts without writing (fail-closed).
// - Targeted line replacement only: each leaked `"url": "<raw>",` line becomes a cleaned
//   url line + a `"queryKeys": [...]` line (same indent, same EOL style); nothing else
//   is touched. No full re-stringify of the document.
// - Before writing back it verifies, in memory:
//     1. value equivalence: JSON.parse(cleaned) deepStrictEqual expected shape derived
//        from JSON.parse(original) with redactUrl applied to every wsConnections entry;
//     2. line diff: a two-pointer walk proving exactly the 13 url lines were replaced
//        (13 replacements, 13 insertions) and every other line is byte-identical.
//
// Re-runnable: `node redact-evidence.mjs` from anywhere; paths resolve from this file.
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
import { redactUrl, scanForCredentials } from '../../../../../apps/web/tests/browser/evidenceRedact.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '..', '..', '..', '..', '..');
const BATCH = resolve(REPO, 'pir', '2026-11-27-001-indicator-strategy-chart');
const REL_FILES = [
  'evidence/r2/final-run/evidence.json',
  'evidence/r2/implementer-final-runs/out-final-1.evidence.json',
  'evidence/r2/implementer-final-runs/out-final-2.evidence.json',
];
// dirty-state digests verified by the planning session (read-only); re-run refuses to
// touch a file that is neither in this state nor already clean.
const DIRTY_DIGESTS = {
  'evidence/r2/final-run/evidence.json': 'c54bc0a352b09b30ddb10ddb4b2d49123529ad8607697e46db4234b35e863134',
  'evidence/r2/implementer-final-runs/out-final-1.evidence.json': 'c76e18a478b0813f44b41163af72a3e3092182d7c0f4f70e5ab03926ddeda628',
  'evidence/r2/implementer-final-runs/out-final-2.evidence.json': '39903a4cddb97703ed34ef4170e5319f7d873980bcefc4642a5dfb7741e91392',
};
const EXPECT_DIRTY = { jwtLike: 11, accessToken: 11, otherSecrets: 2 };

const sha256 = (s) => createHash('sha256').update(s, 'utf8').digest('hex');
const lineOf = (text, charIndex) => text.slice(0, charIndex).split('\n').length;

function detailedCounts(text) {
  const jwtLike = (text.match(/eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}/g) ?? []).length;
  const accessToken = (text.match(/(?<![A-Za-z0-9_])access_token=[A-Za-z0-9._~+%=/-]{4,}/gi) ?? []).length;
  const allSecrets = scanForCredentials(text).querySecrets;
  return { jwtLike, accessToken, otherSecrets: allSecrets - accessToken };
}

let totalReplaced = 0;
for (const rel of REL_FILES) {
  const abs = join(BATCH, rel);
  const raw = readFileSync(abs, 'utf8');
  const beforeDigest = sha256(raw);
  const beforeBytes = Buffer.byteLength(raw, 'utf8');
  const before = detailedCounts(raw);
  console.log(`== file: ${rel}`);
  console.log(`before: sha256=${beforeDigest} bytes=${beforeBytes}`);
  console.log(`before counts: jwtLike=${before.jwtLike} access_token=${before.accessToken} otherSecrets=${before.otherSecrets}`);

  const isKnownDirty = beforeDigest === DIRTY_DIGESTS[rel];
  const isClean = before.jwtLike === 0 && before.otherSecrets === 0;
  if (isClean) {
    console.log('already clean (all counts 0) — skipped, file untouched');
    continue;
  }
  if (!isKnownDirty) {
    throw new Error(`ABORT ${rel}: not in known dirty state (sha256 mismatch) and not clean — refusing to write`);
  }
  if (before.jwtLike !== EXPECT_DIRTY.jwtLike || before.accessToken !== EXPECT_DIRTY.accessToken
    || before.otherSecrets !== EXPECT_DIRTY.otherSecrets) {
    throw new Error(`ABORT ${rel}: unexpected dirty counts ${JSON.stringify(before)}`);
  }

  const eol = raw.includes('\r\n') ? '\r\n' : '\n';
  const beforeLines = raw.split(eol);

  // JSON paths of the leaked urls + their line numbers + uniqueness of each raw url
  const doc = JSON.parse(raw);
  const ws = doc.wsConnections;
  assert.ok(Array.isArray(ws) && ws.length > 0, 'wsConnections array present');
  const entries = ws.map((w, i) => {
    assert.equal(typeof w.url, 'string', `$.wsConnections[${i}].url is a string`);
    return { path: `$.wsConnections[${i}].url`, rawUrl: w.url, ...redactUrl(w.url) };
  });
  const withQuery = entries.filter((e) => e.queryKeys.length > 0);
  assert.equal(entries.length - withQuery.length, 0, 'every recorded ws url carries a query string (dirty state)');

  // Locate the leaked url lines. NOTE: the same raw URL appears on several lines (all
  // 11 marketdata connections carry the same login token; the 2 HMR connections share
  // one Vite token), so uniqueness must NOT be assumed — classify per line instead.
  const urlLineRe = /^([ \t]*)"url": "([^"]*)"(,?)$/;
  const leakByLine = beforeLines.map((line) => {
    const m = urlLineRe.exec(line);
    if (!m) return null;
    const e = entries.find((x) => x.rawUrl === m[2]);
    return e ? { m, e } : null;
  });
  const leakIdx = leakByLine.map((x, idx) => (x ? idx : -1)).filter((x) => x >= 0);
  assert.equal(leakIdx.length, entries.length, 'leaked url line count equals wsConnections length');
  entries.forEach((e, k) => {
    const m = urlLineRe.exec(beforeLines[leakIdx[k]]);
    assert.ok(m && m[2] === e.rawUrl, `leaked line #${k + 1} is $.wsConnections[${k}].url (document order matches array order)`);
  });
  const leakLines = leakIdx.map((idx) => idx + 1);
  const jwtLines = new Set(leakLines);
  for (const m of raw.matchAll(/eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}/g)) {
    const ln = lineOf(raw, m.index);
    assert.ok(jwtLines.has(ln), `jwt match at line ${ln} lies on a wsConnections url line`);
  }
  for (const m of raw.matchAll(/(?<![A-Za-z0-9_])token=[A-Za-z0-9._~+%=/-]{4,}/gi)) {
    const ln = lineOf(raw, m.index);
    assert.ok(jwtLines.has(ln), `token= match at line ${ln} lies on a wsConnections url line`);
  }
  console.log(`token locations (all on wsConnections url lines): ${entries.map((e, k) => `${e.path} line=${leakLines[k]} keys=${JSON.stringify(e.queryKeys)}`).join(', ')}`);

  // targeted line replacement: rewrite exactly the leaked url lines, keep everything else
  const keyLine = (indent, tail, keys) => `${indent}"queryKeys": ${JSON.stringify(keys)}${tail}`;
  const builtLines = [];
  for (let idx = 0; idx < beforeLines.length; idx++) {
    const hit = leakByLine[idx];
    if (!hit) { builtLines.push(beforeLines[idx]); continue; }
    const { m, e } = hit;
    builtLines.push(`${m[1]}"url": ${JSON.stringify(e.url)}${m[3]}`);
    builtLines.push(keyLine(m[1], m[3], e.queryKeys));
  }
  const cleaned = builtLines.join(eol);

  // line-level diff assertion: two-pointer walk, only the 13 url lines differ (13 -> 26)
  const afterLines = cleaned.split(eol);
  let i = 0, j = 0, replaced = 0, inserted = 0;
  while (i < beforeLines.length && j < afterLines.length) {
    if (beforeLines[i] === afterLines[j]) { i += 1; j += 1; continue; }
    const m = /^([ \t]*)"url": "([^"]*)"(,?)$/.exec(beforeLines[i]);
    assert.ok(m, `first differing before-line is a url line (line ${i + 1})`);
    const e = withQuery.find((x) => x.rawUrl === m[2]);
    assert.ok(e, `differing url line belongs to a wsConnections entry (line ${i + 1})`);
    assert.equal(afterLines[j], `${m[1]}"url": ${JSON.stringify(e.url)}${m[3]}`, `cleaned url line (${e.path})`);
    assert.equal(afterLines[j + 1], keyLine(m[1], m[3], e.queryKeys), `queryKeys line (${e.path})`);
    replaced += 1; inserted += 1;
    i += 1; j += 2;
  }
  assert.equal(i, beforeLines.length, 'before lines fully consumed');
  assert.equal(j, afterLines.length, 'after lines fully consumed');
  assert.equal(replaced, 13, 'exactly 13 url lines replaced');
  assert.equal(inserted, 13, 'exactly 13 queryKeys lines inserted');
  assert.equal(afterLines.length, beforeLines.length + 13, 'net +13 lines');
  console.log(`line-level diff: replaced=${replaced} inserted=${inserted} other lines identical: PASS`);

  // value equivalence: same JSON after applying redactUrl to every wsConnections entry
  const beforeDoc = JSON.parse(raw);
  const expected = structuredClone(beforeDoc);
  for (const w of expected.wsConnections) {
    const r = redactUrl(w.url);
    w.url = r.url;
    w.queryKeys = r.queryKeys;
  }
  const afterDoc = JSON.parse(cleaned);
  assert.deepStrictEqual(afterDoc, expected);
  console.log('value equivalence (JSON.parse before vs after, redactUrl applied, deepStrictEqual): PASS');

  // only now write back
  writeFileSync(abs, cleaned, 'utf8');

  const reread = readFileSync(abs, 'utf8');
  const afterDigest = sha256(reread);
  const afterBytes = Buffer.byteLength(reread, 'utf8');
  const after = detailedCounts(reread);
  assert.equal(afterDigest, sha256(cleaned), 'on-disk digest matches in-memory cleaned text');
  assert.deepEqual(after, { jwtLike: 0, accessToken: 0, otherSecrets: 0 }, 'after counts all zero');
  console.log(`after: sha256=${afterDigest} bytes=${afterBytes}`);
  console.log(`after counts: jwtLike=${after.jwtLike} access_token=${after.accessToken} otherSecrets=${after.otherSecrets}`);
  totalReplaced += replaced;
}
console.log(`== done: files=${REL_FILES.length} total url lines replaced=${totalReplaced}`);
