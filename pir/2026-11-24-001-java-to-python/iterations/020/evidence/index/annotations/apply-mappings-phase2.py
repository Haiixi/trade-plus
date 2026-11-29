"""One-shot helper for phase 2 row annotations (kept for traceability).

Usage (from the repository root):
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/annotations/apply-mappings-phase2.py
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAPPINGS = HERE / "mappings.json"

ENGINE_ID = "ev-020-java-baseline"
MD_JAVA_ID = "ev-020-marketdata-read-java"
MD_DUAL_ID = "ev-020-marketdata-read-dual"

# Rows gaining ev-020-java-baseline measured support (auth 7 + bf 2 + crypto 2).
ROWS_11 = [
    "POST /api/v1/auth/register",
    "POST /api/v1/auth/login",
    "GET /api/v1/auth/me",
    "POST /api/v1/auth/refresh",
    "POST /api/v1/auth/logout",
    "POST /api/v1/auth/logout-all",
    "POST /api/v1/auth/change-password",
    "GET /internal/v1/marketdata/binance-futures/checkpoints",
    "POST /internal/v1/marketdata/binance-futures/candles",
    "POST /internal/v1/marketdata/crypto/candles",
    "POST /internal/v1/marketdata/crypto/checkpoints",
]

# Nested record claims verified against the Java DTOs and the real 020
# marketdata samples (fields must actually appear in the recorded bodies):
# - PageResponse{items,page,size,total}; InstrumentResponse(instrumentId,
#   assetClass, venue, symbol, name, baseCurrency, quoteCurrency, productType,
#   status, lastPrice, changePct, volume, asOf, categories) — all 14 appear in
#   the list AND detail samples;
# - CategorySummaryResponse(categoryId, scope, assetClass, name, slug) appears
#   in the DETAIL sample only (the list row's categories are empty), so the
#   nested claim is added to the detail row only;
# - CandleListResponse{items,source,asOf};
#   CandleResponse(instrumentId, venue, interval, openTime, open, high, low,
#   close, volume, source, asOf) — all 11 appear in the candles sample.
EXPECTED_INSTRUMENTS = (
    "200 PageResponse{items:[InstrumentResponse(instrumentId, assetClass, venue, symbol, name, "
    "baseCurrency, quoteCurrency, productType, status, lastPrice, changePct, volume, asOf, "
    "categories)]}；items 按 symbol 升序、过滤 DELISTED；分页 page/size/total（默认 0/50）；每项含最近 "
    "1d 锚点（lastPrice/changePct/volume/asOf，无行情时为 null）；成员分类为 categories（字段见详情行）；只读"
)
EXPECTED_DETAIL = (
    "200 InstrumentResponse(instrumentId, assetClass, venue, symbol, name, baseCurrency, "
    "quoteCurrency, productType, status, lastPrice, changePct, volume, asOf, categories)；"
    "categories 为 CategorySummaryResponse(categoryId, scope, assetClass, name, slug) 成员分类；"
    "最近 1d 锚点为 lastPrice/changePct/volume/asOf（无行情时为 null）；已退市 ID 仍可查到；只读"
)
EXPECTED_CANDLES = (
    "200 CandleListResponse{items:[CandleResponse(instrumentId, venue, interval, openTime, open, "
    "high, low, close, volume, source, asOf)],source,asOf}；金额与时间为字符串（DTO 即 String/Instant "
    "序列化）；to 为开区间——严格早于 to；limit 截断到最新；按 openTime 升序；只读"
)

NOTE_SUFFIX = {
    "GET /api/v1/marketdata/instruments": (
        "；020 行情回放（ev-020-marketdata-read-java/dual，双端 PASS、backend_diff_count=0、零写入零通知）"
        "后按 DTO（PageResponse/InstrumentResponse）与真实样本把嵌套声明补全为机械可核对形式（全部 14 个字段"
        "出现在真实响应中）；成员分类字段只出现在详情行样本，故本行不加 CategorySummaryResponse 嵌套声明。"
    ),
    "GET /api/v1/marketdata/instruments/{instrumentId}": (
        "；020 行情回放后按 DTO（InstrumentResponse/CategorySummaryResponse）与真实样本把嵌套声明补全为"
        "机械可核对形式（14 + 5 个字段全部出现在真实响应中，成员分类含 SYSTEM 分类样本）。"
    ),
    "GET /api/v1/marketdata/candles": (
        "；020 行情回放后按 DTO（CandleListResponse/CandleResponse）与真实样本把嵌套声明补全为机械可核对"
        "形式（11 个字段全部出现在真实响应中）；本映射本次仅 clone-java 回放，双端声明不得来自 "
        "ev-020-marketdata-read-dual（反例 neg16）。"
    ),
}


def add_evidence(row: dict, new_ids: list[str]) -> None:
    evidence = [str(e) for e in row.get("evidence", [])]
    for eid in new_ids:
        if eid not in evidence:
            evidence.append(eid)
    row["evidence"] = evidence


def main() -> int:
    data = json.loads(MAPPINGS.read_text(encoding="utf-8"))
    rows = data["mappings"]
    for key in ROWS_11:
        add_evidence(rows[key], [ENGINE_ID])
    add_evidence(rows["GET /api/v1/marketdata/instruments"], [MD_JAVA_ID, MD_DUAL_ID])
    add_evidence(rows["GET /api/v1/marketdata/instruments/{instrumentId}"], [MD_JAVA_ID, MD_DUAL_ID])
    add_evidence(rows["GET /api/v1/marketdata/candles"], [MD_JAVA_ID])
    rows["GET /api/v1/marketdata/instruments"]["expected"] = EXPECTED_INSTRUMENTS
    rows["GET /api/v1/marketdata/instruments/{instrumentId}"]["expected"] = EXPECTED_DETAIL
    rows["GET /api/v1/marketdata/candles"]["expected"] = EXPECTED_CANDLES
    for key, suffix in NOTE_SUFFIX.items():
        notes = str(rows[key].get("notes", ""))
        if suffix not in notes:
            rows[key]["notes"] = notes + suffix
    MAPPINGS.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("annotated rows:", len(ROWS_11), "+ 3 marketdata GET rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
