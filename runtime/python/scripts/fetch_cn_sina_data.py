#!/usr/bin/env python3
"""Fetch recent A-share daily candles from Sina into the vendor CSV interchange format."""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx


DEFAULT_DATABASE_URL = "postgresql://tradepulse:tradepulse@localhost:5432/tradepulse"
SHANGHAI = ZoneInfo("Asia/Shanghai")
HEADERS = (
    "股票代码",
    "股票名称",
    "交易日期",
    "开盘价",
    "最高价",
    "最低价",
    "收盘价",
    "前收盘价",
    "成交量",
    "成交额",
    "流通市值",
    "总市值",
)


@dataclass(frozen=True)
class Stock:
    instrument_id: str
    provider_code: str
    name: str


@dataclass(frozen=True)
class FetchResult:
    stock: Stock
    rows: list[dict[str, str]]


def provider_code(symbol: str) -> str:
    code, separator, market = symbol.partition(".")
    if not separator or len(code) != 6 or not code.isdigit():
        raise ValueError(f"unsupported CN symbol: {symbol}")
    prefix = {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(market.upper())
    if prefix is None:
        raise ValueError(f"unsupported CN market: {symbol}")
    return prefix + code


def parse_jsonp(payload: str) -> list[dict[str, str]]:
    start = payload.find("([")
    end = payload.rfind("]);")
    if start < 0 or end < 0:
        raise ValueError("unexpected Sina JSONP response")
    parsed: Any = json.loads(payload[start + 1 : end + 1])
    if not isinstance(parsed, list):
        raise ValueError("unexpected Sina K-line payload")
    result: list[dict[str, str]] = []
    for item in parsed:
        if not isinstance(item, dict):
            raise ValueError("unexpected Sina K-line row")
        required = ("day", "open", "high", "low", "close", "volume")
        if any(key not in item for key in required):
            raise ValueError("incomplete Sina K-line row")
        result.append({key: str(item[key]) for key in required})
    return result


def load_stocks(database_url: str) -> list[Stock]:
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required to load the CN instrument universe") from exc

    with psycopg.connect(database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT instrument_id, symbol, name
                FROM instruments
                WHERE asset_class = 'CN_STOCK'
                  AND venue = 'CN'
                  AND symbol ~ '^[0-9]{6}\\.(SH|SZ|BJ)$'
                  AND status = 'ACTIVE'
                ORDER BY instrument_id
                """
            )
            return [
                Stock(instrument_id, provider_code(symbol), name)
                for instrument_id, symbol, name in cursor.fetchall()
            ]


def fetch_one(
    client: httpx.Client,
    stock: Stock,
    from_date: date,
    to_date: date,
    data_len: int,
    retries: int,
) -> FetchResult:
    url = (
        "https://quotes.sina.cn/cn/api/jsonp_v2.php/"
        f"var%20_KLC_{stock.provider_code}=/CN_MarketData.getKLineData"
    )
    params = {
        "symbol": stock.provider_code,
        "scale": "240",
        "ma": "no",
        "datalen": str(data_len),
    }
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            response = client.get(url, params=params)
            response.raise_for_status()
            rows = [
                row
                for row in parse_jsonp(response.text)
                if from_date <= date.fromisoformat(row["day"]) <= to_date
            ]
            return FetchResult(stock, rows)
        except (httpx.HTTPError, ValueError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(min(2**attempt, 4))
    raise RuntimeError(f"{stock.provider_code}: {last_error}")


def write_result(directory: Path, result: FetchResult) -> None:
    path = directory / f"{result.stock.provider_code}.csv"
    with path.open("w", encoding="gb18030", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(HEADERS)
        for row in result.rows:
            writer.writerow(
                (
                    result.stock.provider_code,
                    result.stock.name,
                    row["day"],
                    row["open"],
                    row["high"],
                    row["low"],
                    row["close"],
                    "",
                    row["volume"],
                    "",
                    "",
                    "",
                )
            )


def fetch_all(
    database_url: str,
    output_dir: Path,
    from_date: date,
    to_date: date,
    *,
    workers: int,
    timeout: float,
    retries: int,
    limit: int | None,
) -> tuple[int, int, int]:
    stocks = load_stocks(database_url)
    if limit is not None:
        stocks = stocks[:limit]
    if not stocks:
        raise ValueError("CN instrument universe is empty")
    if output_dir.exists():
        raise ValueError(f"output directory already exists: {output_dir}")

    temp_dir = output_dir.parent / f".{output_dir.name}.tmp-{uuid.uuid4().hex}"
    temp_dir.mkdir(parents=True)
    data_len = min(max((to_date - from_date).days + 10, 10), 1023)
    row_count = 0
    empty_count = 0
    failed_count = 0
    failed_samples: list[str] = []
    started = time.monotonic()
    try:
        limits = httpx.Limits(
            max_connections=max(workers, 1), max_keepalive_connections=max(workers, 1)
        )
        headers = {
            "User-Agent": "Mozilla/5.0 (TradePulse marketdata collector)",
            "Accept": "*/*",
        }
        with httpx.Client(
            timeout=timeout, follow_redirects=True, limits=limits, headers=headers
        ) as client:
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = {
                    executor.submit(
                        fetch_one,
                        client,
                        stock,
                        from_date,
                        to_date,
                        data_len,
                        retries,
                    ): stock
                    for stock in stocks
                }
                for index, future in enumerate(as_completed(futures), start=1):
                    stock = futures[future]
                    try:
                        result = future.result()
                    except RuntimeError as exc:
                        # 456 限流等持续性错误只影响单个 symbol：写仅表头文件，
                        # 让导入侧登记 missing（NOT_IN_SOURCE_DATE），不中断整轮
                        failed_count += 1
                        if len(failed_samples) < 5:
                            failed_samples.append(str(exc))
                        write_result(temp_dir, FetchResult(stock, []))
                    else:
                        write_result(temp_dir, result)
                        row_count += len(result.rows)
                        if not result.rows:
                            empty_count += 1
                    if index % 250 == 0 or index == len(stocks):
                        print(
                            f"fetched {index:,}/{len(stocks):,} symbols, "
                            f"rows={row_count:,}, empty={empty_count:,}, "
                            f"failed={failed_count:,}, "
                            f"elapsed={time.monotonic() - started:.1f}s",
                            flush=True,
                        )
        if failed_count == len(stocks):
            raise RuntimeError(
                "all symbol fetches failed; last errors: " + "; ".join(failed_samples)
            )

        now = datetime.now(SHANGHAI)
        (temp_dir / "timestamp.txt").write_text(
            f"SINA,{now:%Y-%m-%d %H:%M:%S}\n", encoding="ascii"
        )
        (temp_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "provider": "SINA",
                    "fromDate": from_date.isoformat(),
                    "toDate": to_date.isoformat(),
                    "instruments": len(stocks),
                    "rows": row_count,
                    "empty": empty_count,
                    "collectedAt": now.isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        temp_dir.rename(output_dir)
        return len(stocks), row_count, empty_count
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--from-date", type=date.fromisoformat, required=True)
    parser.add_argument(
        "--to-date", type=date.fromisoformat, default=datetime.now(SHANGHAI).date()
    )
    parser.add_argument(
        "--database-url",
        default=os.getenv("TRADEPULSE_DATABASE_URL", DEFAULT_DATABASE_URL),
    )
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--limit", type=int)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.from_date > args.to_date:
            raise ValueError("--from-date must not be after --to-date")
        if args.workers < 1 or args.retries < 0 or args.timeout <= 0:
            raise ValueError("workers/timeout/retries values are invalid")
        output_dir = args.output_dir.expanduser().resolve()
        instruments, rows, empty = fetch_all(
            args.database_url,
            output_dir,
            args.from_date,
            args.to_date,
            workers=args.workers,
            timeout=args.timeout,
            retries=args.retries,
            limit=args.limit,
        )
        print(
            f"saved provider=SINA instruments={instruments:,}, rows={rows:,}, "
            f"empty={empty:,}, output={output_dir}"
        )
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
