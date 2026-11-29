// apps/web/src/shared/http/errors.ts
var ApiError = class extends Error {
  code;
  status;
  constructor(status, code, message) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
};

// apps/web/src/shared/http/client.ts
var API_BASE = "http://127.0.0.1:33065";
var authBindings = null;
function bindHttpAuth(bindings) {
  authBindings = bindings;
}
async function parseError(res) {
  let code = "HTTP_ERROR";
  let message = res.statusText || `HTTP ${res.status}`;
  try {
    const body = await res.json();
    if (body.code) code = body.code;
    if (body.message) message = body.message;
  } catch {
  }
  return new ApiError(res.status, code, message);
}
async function requestWithAuth(path, options = {}) {
  const { skipAuth, headers, ...rest } = options;
  const url = path.startsWith("http") ? path : `${API_BASE}${path}`;
  const buildHeaders = () => {
    const h = new Headers(headers);
    if (!h.has("Content-Type") && rest.body != null && !(rest.body instanceof FormData)) {
      h.set("Content-Type", "application/json");
    }
    if (!skipAuth && authBindings) {
      const token = authBindings.getAccessToken();
      if (token) h.set("Authorization", `Bearer ${token}`);
    }
    return h;
  };
  let res = await fetch(url, { ...rest, headers: buildHeaders() });
  if (res.status === 401 && !skipAuth && authBindings) {
    const refreshed = await authBindings.tryRefresh();
    if (refreshed) {
      res = await fetch(url, { ...rest, headers: buildHeaders() });
    }
  }
  return res;
}
async function apiFetch(path, options = {}) {
  const res = await requestWithAuth(path, options);
  if (res.status === 204) {
    return void 0;
  }
  if (!res.ok) {
    throw await parseError(res);
  }
  if (res.headers.get("content-length") === "0") {
    return void 0;
  }
  const text = await res.text();
  if (!text) return void 0;
  return JSON.parse(text);
}

// apps/web/src/features/markets/api.ts
function qs(params) {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === void 0 || v === null || v === "") continue;
    sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}
async function fetchInstruments(opts) {
  return apiFetch(
    `/api/v1/marketdata/instruments${qs({
      assetClass: opts.assetClass,
      q: opts.q,
      categoryId: opts.categoryId,
      page: opts.page ?? 0,
      size: opts.size ?? 50
    })}`
  );
}
async function fetchInstrument(instrumentId) {
  return apiFetch(
    `/api/v1/marketdata/instruments/${encodeURIComponent(instrumentId)}`
  );
}
async function fetchCandles(opts) {
  return apiFetch(
    `/api/v1/marketdata/candles${qs({
      instrumentId: opts.instrumentId,
      interval: opts.interval,
      limit: opts.limit ?? 300,
      from: opts.from,
      to: opts.to
    })}`
  );
}

// pir/2026-11-24-001-java-to-python/iterations/021/evidence/marketdata-candles/client/entry.mjs
var MODE = process.env.PIR21_CHAIN_MODE || "normal";
var record = {
  mode: MODE,
  selected: null,
  candlesQuery: null,
  errors: [],
  requests: []
};
var realFetch = globalThis.fetch;
globalThis.fetch = async (input, init) => {
  const url = typeof input === "string" ? input : input.url;
  const initHeaders = init && init.headers;
  let hasAuth = false;
  if (initHeaders) {
    if (typeof initHeaders.has === "function") {
      hasAuth = initHeaders.has("Authorization");
    } else if (Array.isArray(initHeaders)) {
      hasAuth = initHeaders.some(
        ([name]) => String(name).toLowerCase() === "authorization"
      );
    } else {
      hasAuth = Object.keys(initHeaders).some(
        (name) => name.toLowerCase() === "authorization"
      );
    }
  }
  const res = await realFetch(input, init);
  let body = null;
  try {
    body = JSON.parse(await res.clone().text());
  } catch {
    body = "<non-json>";
  }
  record.requests.push({
    url,
    method: init && init.method || "GET",
    hasAuth,
    status: res.status,
    contentType: res.headers.get("content-type"),
    body
  });
  return res;
};
var noAuth = MODE === "no-auth";
bindHttpAuth({
  getAccessToken: () => noAuth ? null : process.env.PIR21_TOKEN || null,
  tryRefresh: async () => false
});
function errorOf(where, err) {
  return {
    where,
    name: err && err.name,
    status: err && typeof err.status === "number" ? err.status : null,
    code: err && err.code ? err.code : null,
    message: err && err.message ? err.message : String(err)
  };
}
async function main() {
  let chosenId = null;
  try {
    const list = await fetchInstruments({ assetClass: "CRYPTO", q: "Bit" });
    const items = Array.isArray(list.items) ? list.items : [];
    chosenId = items.length > 0 ? items[0].instrumentId : null;
    record.selected = {
      from: "items[0].instrumentId",
      total: list.total,
      item_count: items.length,
      symbol: items.length > 0 ? items[0].symbol : null,
      instrumentId: chosenId
    };
  } catch (err) {
    record.errors.push(errorOf("fetchInstruments", err));
    return;
  }
  if (chosenId == null) return;
  try {
    await fetchInstrument(chosenId);
  } catch (err) {
    record.errors.push(errorOf("fetchInstrument", err));
    return;
  }
  let candlesId = chosenId;
  if (MODE === "wrong-id") {
    candlesId = "BINANCE:SPOT:ZECUSDT";
  }
  record.candlesQuery = { instrumentId: candlesId, interval: "1d" };
  try {
    await fetchCandles({ instrumentId: candlesId, interval: "1d" });
  } catch (err) {
    record.errors.push(errorOf("fetchCandles", err));
  }
}
main().catch((err) => {
  record.errors.push(errorOf("unhandled", err));
}).finally(() => {
  process.stdout.write(JSON.stringify(record));
});
