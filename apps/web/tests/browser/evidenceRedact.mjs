// evidenceRedact.mjs — evidence redaction primitives shared by the chart-studies E2E driver
// and its unit tests. Node stdlib only, no side effects at import time.
import { writeFileSync } from 'node:fs';
//
// Goal: no credential (login JWT, secret query parameter) may ever reach a persisted
// evidence artifact. WS URLs are stored as protocol//host[:port]/path plus the list of
// query parameter NAMES (never values); free text that may embed URLs (page exceptions,
// console errors, step error/stack) is scrubbed; every evidence file write is guarded by
// a fail-closed credential scan.

const JWT_LIKE_RE = /eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}/g;
const JWT_LIKE_SRC = 'eyJ[A-Za-z0-9_-]{4,}\\.[A-Za-z0-9_-]{4,}\\.[A-Za-z0-9_-]{4,}';

// Query parameter names whose values must never be persisted. Alternation order matters:
// longer keys first, so `access_token` matches before `token`. A lookbehind boundary keeps
// `token` from matching inside `access_token`/`mytoken`. Matching is CASE-INSENSITIVE
// ('gi' flag) so `Access_Token=` / `TOKEN=` are caught too. The value charset covers
// standard base64 (+, /, =) and percent-encoding (%) on top of base64url/hex characters,
// and requires a MINIMUM LENGTH OF 4 so that prose/templates do not match: an empty or
// short value after `token=` (backtick-quoted mentions, `?token=${...}` templates,
// `?token=` followed by a quote/backtick/whitespace) never matches, while every real
// JWT / random / base64url (incl. hyphens) / UUID / percent-encoded credential does.
// Values terminate at `&`, whitespace, quotes, <, > and backtick. redactText and
// scanForCredentials share this exact source, so "scrubbed output scans zero" holds for
// every matched shape.
const SECRET_QUERY_KEYS = ['access_token', 'api_key', 'apikey', 'token', 'secret', 'password', 'authorization'];
const SECRET_QUERY_SRC = `(?<![A-Za-z0-9_])(?:${SECRET_QUERY_KEYS.join('|')})=[A-Za-z0-9._~+%=/-]{4,}`;

export const REDACTED = '<redacted>';

/**
 * Redact a URL for evidence persistence.
 * Keeps protocol//host[:port]/path only — drops userinfo, query string and fragment.
 * Returns the query parameter NAMES (original order, values dropped).
 * Non-string or unparseable input yields { url: '<redacted>', queryKeys: [] }.
 */
export function redactUrl(rawUrl) {
  if (typeof rawUrl !== 'string' || rawUrl.length === 0) {
    return { url: REDACTED, queryKeys: [] };
  }
  let u;
  try {
    u = new URL(rawUrl);
  } catch {
    return { url: REDACTED, queryKeys: [] };
  }
  return { url: `${u.protocol}//${u.host}${u.pathname}`, queryKeys: [...u.searchParams.keys()] };
}

/**
 * Scrub free text that may embed URLs: replaces JWT-shaped strings and the values of
 * secret query parameters (access_token/token/apikey/api_key/secret/password/authorization)
 * with '<redacted>'. Non-string input is returned unchanged.
 */
export function redactText(text) {
  if (typeof text !== 'string') return text;
  let out = text.replace(JWT_LIKE_RE, REDACTED);
  out = out.replace(new RegExp(SECRET_QUERY_SRC, 'gi'), (m) => {
    const eq = m.indexOf('=');
    return `${m.slice(0, eq)}=${REDACTED}`;
  });
  return out;
}

/**
 * Count credential-shaped matches in text (counts only — never returns matched text).
 * jwtLike: JWT-shaped three-segment strings. querySecrets: secret-keyed query values.
 */
export function scanForCredentials(text) {
  const s = typeof text === 'string' ? text : '';
  const jwtLike = (s.match(new RegExp(JWT_LIKE_SRC, 'g')) ?? []).length;
  const querySecrets = (s.match(new RegExp(SECRET_QUERY_SRC, 'gi')) ?? []).length;
  return { jwtLike, querySecrets };
}

/**
 * Record a Network.webSocketCreated event safely: pushes
 * { index, url: redacted, queryKeys: names, ts } onto `list` and returns the record.
 */
export function recordWsConnection(list, rawUrl, ts) {
  const record = { index: list.length + 1, ...redactUrl(rawUrl), ts };
  list.push(record);
  return record;
}

/**
 * Fail-closed evidence writer: scans `text` and refuses to write anything when a
 * credential-shaped match is present. The thrown error contains rule names and counts
 * only — never the matched text.
 */
export function writeEvidenceFile(filePath, text) {
  const counts = scanForCredentials(text);
  if (counts.jwtLike > 0 || counts.querySecrets > 0) {
    const rules = [
      ...(counts.jwtLike > 0 ? [`jwtLike=${counts.jwtLike}`] : []),
      ...(counts.querySecrets > 0 ? [`querySecrets=${counts.querySecrets}`] : []),
    ];
    throw new Error(`evidence write blocked by redact guard: ${rules.join(', ')}`);
  }
  writeFileSync(filePath, text);
}
