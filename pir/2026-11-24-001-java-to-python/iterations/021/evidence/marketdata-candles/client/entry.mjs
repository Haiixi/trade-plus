// Round 21 evidence: drives the REAL web client consumption chain
//   fetchInstruments({assetClass:'CRYPTO', q:'Bit'})
//     -> fetchInstrument(id from the list response)
//     -> fetchCandles({instrumentId: id, interval:'1d'})
// through shared/http apiFetch. The imported modules are the ORIGINAL,
// READ-ONLY repo sources (apps/web/src/features/markets/api.ts and
// apps/web/src/shared/http) - nothing here re-implements them.
//
// Build: client/build.sh <api-base> <outfile> bundles this entry with esbuild
// and injects the run's loopback base at BUILD time via
// --define:import.meta.env.VITE_API_BASE_URL (client.ts reads it).
//
// Runtime inputs (environment only, never persisted):
//   PIR21_TOKEN       the seed login's bearer token (bound via bindHttpAuth)
//   PIR21_CHAIN_MODE  normal | wrong-id | no-auth
//                     wrong-id/no-auth are NEGATIVE CONTROL modes used by
//                     the checks driver; the normal chain never pre-codes
//                     any id - the id flows from the list response through
//                     the module's own arguments (encodeURIComponent in
//                     fetchInstrument puts the encoded form on the wire).
//
// The fetch wrapper records per request: full URL, method, whether an
// Authorization header was PRESENT (never its value), status code, media
// type and the complete response body. The record is written to stdout as a
// single JSON document.

import {
  fetchInstruments,
  fetchInstrument,
  fetchCandles,
} from '../../../../../../../apps/web/src/features/markets/api';
import { bindHttpAuth } from '../../../../../../../apps/web/src/shared/http';

const MODE = process.env.PIR21_CHAIN_MODE || 'normal';
const record = {
  mode: MODE,
  selected: null,
  candlesQuery: null,
  errors: [],
  requests: [],
};

const realFetch = globalThis.fetch;
globalThis.fetch = async (input, init) => {
  const url = typeof input === 'string' ? input : input.url;
  const initHeaders = init && init.headers;
  let hasAuth = false;
  if (initHeaders) {
    if (typeof initHeaders.has === 'function') {
      hasAuth = initHeaders.has('Authorization');
    } else if (Array.isArray(initHeaders)) {
      hasAuth = initHeaders.some(
        ([name]) => String(name).toLowerCase() === 'authorization',
      );
    } else {
      hasAuth = Object.keys(initHeaders).some(
        (name) => name.toLowerCase() === 'authorization',
      );
    }
  }
  const res = await realFetch(input, init);
  let body = null;
  try {
    body = JSON.parse(await res.clone().text());
  } catch {
    body = '<non-json>';
  }
  record.requests.push({
    url,
    method: (init && init.method) || 'GET',
    hasAuth,
    status: res.status,
    contentType: res.headers.get('content-type'),
    body,
  });
  return res;
};

// Round 21 contract: bind the token through bindHttpAuth exactly like the
// app shell does. no-auth binds a NULL token (negative control).
const noAuth = MODE === 'no-auth';
bindHttpAuth({
  getAccessToken: () => (noAuth ? null : process.env.PIR21_TOKEN || null),
  tryRefresh: async () => false,
});

function errorOf(where, err) {
  return {
    where,
    name: err && err.name,
    status: err && typeof err.status === 'number' ? err.status : null,
    code: err && err.code ? err.code : null,
    message: err && err.message ? err.message : String(err),
  };
}

async function main() {
  // cl01 - search like a real user: CRYPTO filtered, q=Bit.
  let chosenId = null;
  try {
    const list = await fetchInstruments({ assetClass: 'CRYPTO', q: 'Bit' });
    const items = Array.isArray(list.items) ? list.items : [];
    chosenId = items.length > 0 ? items[0].instrumentId : null;
    record.selected = {
      from: 'items[0].instrumentId',
      total: list.total,
      item_count: items.length,
      symbol: items.length > 0 ? items[0].symbol : null,
      instrumentId: chosenId,
    };
  } catch (err) {
    record.errors.push(errorOf('fetchInstruments', err));
    return;
  }
  if (chosenId == null) return;

  // cl02 - pass the selected id AS-IS to the detail fetch.
  try {
    await fetchInstrument(chosenId);
  } catch (err) {
    record.errors.push(errorOf('fetchInstrument', err));
    return;
  }

  // cl03 - pass the same selected id to the candles fetch.
  let candlesId = chosenId;
  if (MODE === 'wrong-id') {
    candlesId = 'BINANCE:SPOT:ZECUSDT'; // deliberate deviation (checks only)
  }
  record.candlesQuery = { instrumentId: candlesId, interval: '1d' };
  try {
    await fetchCandles({ instrumentId: candlesId, interval: '1d' });
  } catch (err) {
    record.errors.push(errorOf('fetchCandles', err));
  }
}

main()
  .catch((err) => {
    record.errors.push(errorOf('unhandled', err));
  })
  .finally(() => {
    process.stdout.write(JSON.stringify(record));
  });
