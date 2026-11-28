// evidenceRedact.test.mjs — unit tests for the evidence redaction primitives.
// All token-like strings below are SYNTHETIC (never real credentials).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, existsSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {
  REDACTED,
  redactUrl,
  redactText,
  scanForCredentials,
  recordWsConnection,
  writeEvidenceFile,
} from './evidenceRedact.mjs';

const SYN_JWT = 'eyJfakeheader.payloadbytes.sigbytes_-';
const SYN_RANDOM = 'r4nd0m-vite-hmr-t0ken';

test('redactUrl strips query string from a ws URL carrying a synthetic access_token JWT', () => {
  const raw = `ws://127.0.0.1:5173/ws/marketdata?access_token=${SYN_JWT}`;
  const r = redactUrl(raw);
  const serialized = JSON.stringify(r);
  assert.ok(!serialized.includes(SYN_JWT), 'result must not contain the token substring');
  assert.equal(r.queryKeys.length, 1);
  assert.deepEqual(r.queryKeys, ['access_token']);
  assert.ok(!r.url.includes('?'), 'url must not contain a query string');
  assert.ok(r.url.startsWith('ws://127.0.0.1:5173/ws/marketdata'), 'url keeps protocol//host/path');
});

test('redactUrl handles the ?token= (Vite HMR) form', () => {
  const raw = `ws://127.0.0.1:5173/?token=${SYN_RANDOM}`;
  const r = redactUrl(raw);
  assert.ok(!JSON.stringify(r).includes(SYN_RANDOM));
  assert.deepEqual(r.queryKeys, ['token']);
  assert.equal(r.url, 'ws://127.0.0.1:5173/');
});

test('redactUrl keeps multiple query param names in order, values dropped', () => {
  const raw = `ws://h.example:1234/p?a=1&access_token=${SYN_JWT}&zz=9`;
  const r = redactUrl(raw);
  assert.deepEqual(r.queryKeys, ['a', 'access_token', 'zz']);
  assert.ok(!JSON.stringify(r).includes(SYN_JWT));
  assert.ok(!r.url.includes('a=1'));
});

test('redactUrl drops userinfo', () => {
  const raw = 'ws://user:p4ss@127.0.0.1:5173/ws/marketdata?x=1';
  const r = redactUrl(raw);
  assert.equal(r.url, 'ws://127.0.0.1:5173/ws/marketdata');
  assert.ok(!r.url.includes('user') && !r.url.includes('p4ss'));
  assert.deepEqual(r.queryKeys, ['x']);
});

test('redactUrl drops fragment', () => {
  const r = redactUrl(`http://127.0.0.1:5173/page#section?access_token=${SYN_JWT}`);
  assert.equal(r.url, 'http://127.0.0.1:5173/page');
  assert.deepEqual(r.queryKeys, []);
});

test('redactUrl returns safe placeholder for non-string and unparseable input', () => {
  for (const bad of [null, undefined, 42, {}, 'not a url', '//no-scheme/path']) {
    const r = redactUrl(bad);
    assert.deepEqual(r, { url: REDACTED, queryKeys: [] }, `input: ${String(bad)}`);
  }
});

test('recordWsConnection pushes a record without the token', () => {
  const list = [];
  const rec = recordWsConnection(list, `ws://127.0.0.1:5173/ws/marketdata?access_token=${SYN_JWT}`, 1234);
  assert.equal(list.length, 1);
  assert.equal(list[0], rec);
  assert.equal(rec.index, 1);
  assert.equal(rec.ts, 1234);
  assert.ok(!JSON.stringify(rec).includes(SYN_JWT));
  assert.deepEqual(rec.queryKeys, ['access_token']);
  const rec2 = recordWsConnection(list, `ws://127.0.0.1:5173/?token=${SYN_RANDOM}`, 5678);
  assert.equal(rec2.index, 2);
  assert.ok(!JSON.stringify(list).includes(SYN_RANDOM));
});

test('redactText scrubs a websocket-failure message carrying a synthetic JWT query', () => {
  const raw = `WebSocket connection to 'ws://127.0.0.1:5173/ws/marketdata?access_token=${SYN_JWT}' failed: Error during WebSocket handshake`;
  const out = redactText(raw);
  assert.ok(!out.includes(SYN_JWT), 'output must not contain the token substring');
  assert.ok(out.includes(REDACTED), 'output contains the redaction placeholder');
  assert.ok(out.includes('WebSocket connection to'), 'non-credential text is preserved');
  assert.ok(scanForCredentials(out).jwtLike === 0, 'redacted output scans clean');
});

test('redactText scrubs standalone JWT-shaped strings and secret query values', () => {
  const raw = `Bearer ${SYN_JWT} and ?token=${SYN_RANDOM} and apikey=plain-secret-1`;
  const out = redactText(raw);
  // exact-shape assertion: every replacement must replace the WHOLE value, leaving no
  // tail of any original value behind (guards against partial-scrub regressions)
  assert.equal(out, 'Bearer <redacted> and ?token=<redacted> and apikey=<redacted>');
  assert.deepEqual(scanForCredentials(out), { jwtLike: 0, querySecrets: 0 });
});

test('base64url values containing hyphens are replaced as a whole', () => {
  const out = redactText('x?token=AbC-DEF_123');
  assert.equal(out, 'x?token=<redacted>');
  assert.deepEqual(scanForCredentials('x?token=AbC-DEF_123'), { jwtLike: 0, querySecrets: 1 });
  assert.deepEqual(scanForCredentials(out), { jwtLike: 0, querySecrets: 0 });
});

test('UUID-shaped values are replaced as a whole', () => {
  const out = redactText('x?token=3f2a9c1e-7b4d-4e8a-9c21-5d6e7f8a9b0c');
  assert.equal(out, 'x?token=<redacted>');
  assert.deepEqual(scanForCredentials('x?token=3f2a9c1e-7b4d-4e8a-9c21-5d6e7f8a9b0c'), { jwtLike: 0, querySecrets: 1 });
  assert.deepEqual(scanForCredentials(out), { jwtLike: 0, querySecrets: 0 });
});

test('values covering every legal value character are replaced as a whole', () => {
  // letters, digits and every special in the charset: . _ ~ - + % = /
  const value = 'Aa0._~-+%=/Zz9';
  const out = redactText(`x?token=${value}`);
  assert.equal(out, 'x?token=<redacted>');
  assert.deepEqual(scanForCredentials(`x?token=${value}`), { jwtLike: 0, querySecrets: 1 });
  assert.deepEqual(scanForCredentials(out), { jwtLike: 0, querySecrets: 0 });
});

test('standard base64 values (with +, /, =) are replaced as a whole', () => {
  const out = redactText('x?token=AbC+/12==');
  assert.equal(out, 'x?token=<redacted>');
  assert.deepEqual(scanForCredentials('x?token=AbC+/12=='), { jwtLike: 0, querySecrets: 1 });
  assert.deepEqual(scanForCredentials(out), { jwtLike: 0, querySecrets: 0 });
});

test('percent-encoded values are replaced as a whole', () => {
  const out = redactText('x?access_token=abc%2Bdef%3D');
  assert.equal(out, 'x?access_token=<redacted>');
  assert.deepEqual(scanForCredentials('x?access_token=abc%2Bdef%3D'), { jwtLike: 0, querySecrets: 1 });
  assert.deepEqual(scanForCredentials(out), { jwtLike: 0, querySecrets: 0 });
});

test('case-insensitive key names are counted by the guard and scrubbed', () => {
  for (const sample of ['x?Access_Token=abcdefghijklmnop', 'x?TOKEN=r4nd0m-vite-hmr', 'x?Api_Key=AbCdEfGh1234']) {
    const before = scanForCredentials(sample);
    assert.ok(before.querySecrets >= 1, `guard must count before scrubbing: ${sample}`);
    const out = redactText(sample);
    assert.ok(!out.toLowerCase().includes('abcdefghijklmnop'), `value must be scrubbed: ${sample}`);
    const after = scanForCredentials(out);
    assert.deepEqual(after, { jwtLike: 0, querySecrets: 0 }, `scrubbed output must scan zero: ${sample}`);
  }
});

test('guard refuses payloads carrying any base64 / percent / uppercase-key shape', () => {
  const shapes = ['x?token=AbC+/12==', 'x?access_token=abc%2Bdef%3D', 'x?Access_Token=abcdefghijklmnop'];
  for (const shape of shapes) {
    const dir = mkdtempSync(join(tmpdir(), 'evidence-redact-test-'));
    const file = join(dir, 'dirty.json');
    try {
      assert.throws(
        () => writeEvidenceFile(file, JSON.stringify({ u: shape })),
        (err) => /querySecrets=1/.test(String(err)) && !String(err).includes(shape.slice(2)),
      );
      assert.equal(existsSync(file), false, 'file must not be created');
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  }
});

test('prose and templates stay at zero hits (no false positives)', () => {
  const samples = [
    'the ws url carries a `?token=` query parameter',
    'connect to ws://127.0.0.1:5173/?token=${SOME_TEMPLATE_VAR}',
    "config: token='abc' is quoted prose",
    'token= followed by whitespace stays prose',
    'x?token=abc (value shorter than 4 chars)',
  ];
  for (const s of samples) {
    assert.deepEqual(scanForCredentials(s), { jwtLike: 0, querySecrets: 0 }, `must not match: ${s}`);
    assert.equal(redactText(s), s, `redactText must leave it unchanged: ${s}`);
  }
});

test('redactText leaves clean text unchanged and non-strings untouched', () => {
  const clean = 'GET /api/v1/chart-studies/sessions 201';
  assert.equal(redactText(clean), clean);
  assert.equal(redactText(null), null);
  assert.equal(redactText(undefined), undefined);
  assert.equal(redactText(42), 42);
});

test('scanForCredentials counts only, without returning matched text', () => {
  const s = `a?access_token=${SYN_JWT} b?token=${SYN_RANDOM} clean?x=1`;
  const c = scanForCredentials(s);
  assert.deepEqual(c, { jwtLike: 1, querySecrets: 2 });
  assert.ok(!JSON.stringify(c).includes(SYN_JWT));
  assert.deepEqual(scanForCredentials('no secrets here'), { jwtLike: 0, querySecrets: 0 });
  assert.deepEqual(scanForCredentials(null), { jwtLike: 0, querySecrets: 0 });
});

test('writeEvidenceFile throws on credential-bearing payload and creates no file', () => {
  const dir = mkdtempSync(join(tmpdir(), 'evidence-redact-test-'));
  const file = join(dir, 'dirty.json');
  try {
    const payload = JSON.stringify({ wsConnections: [{ url: `ws://h/p?access_token=${SYN_JWT}` }] });
    assert.throws(
      () => writeEvidenceFile(file, payload),
      (err) => {
        assert.ok(!String(err).includes(SYN_JWT), 'error message must not contain the token');
        assert.ok(/jwtLike=1/.test(String(err)), 'error message names the rule and count');
        return true;
      },
    );
    assert.equal(existsSync(file), false, 'file must not be created');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('writeEvidenceFile writes clean payload; read-back scans all-zero', () => {
  const dir = mkdtempSync(join(tmpdir(), 'evidence-redact-test-'));
  const file = join(dir, 'clean.json');
  try {
    const payload = JSON.stringify({
      wsConnections: [{ index: 1, url: 'ws://127.0.0.1:5173/ws/marketdata', queryKeys: ['access_token'], ts: 1 }],
    });
    writeEvidenceFile(file, payload);
    assert.equal(existsSync(file), true);
    const back = readFileSync(file, 'utf8');
    const c = scanForCredentials(back);
    assert.deepEqual(c, { jwtLike: 0, querySecrets: 0 });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
