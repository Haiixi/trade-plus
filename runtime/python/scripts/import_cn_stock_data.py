#!/usr/bin/env python3
"""Validate, full-refresh, or increment TradePulse CN daily data from vendor CSV files."""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Iterable
from zoneinfo import ZoneInfo


EXPECTED_HEADERS = (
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
CODE_PATTERN = re.compile(r"^(sh|sz|bj)(\d{6})$", re.IGNORECASE)
NUMBER_PATTERN = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
MARKET_SUFFIX = {"sh": "SH", "sz": "SZ", "bj": "BJ"}
DEFAULT_DATABASE_URL = "postgresql://tradepulse:tradepulse@localhost:5432/tradepulse"
DEFAULT_CHUNK_BYTES = 4 * 1024 * 1024
SHANGHAI = ZoneInfo("Asia/Shanghai")


@dataclass(frozen=True)
class InstrumentRow:
    instrument_id: str
    symbol: str
    name: str


@dataclass(frozen=True)
class ScanResult:
    instrument: InstrumentRow
    candle_count: int
    skipped_count: int
    repaired_count: int
    first_date: str
    last_date: str


@dataclass(frozen=True)
class IncrementResult:
    instrument_count: int
    candle_count: int
    skipped_count: int
    repaired_count: int
    first_date: str
    last_date: str
    inserted_count: int
    updated_count: int
    unchanged_count: int
    missing_count: int
    run_id: str


class CopyBuffer:
    def __init__(self, write: Callable[[str], None], chunk_bytes: int = DEFAULT_CHUNK_BYTES):
        self._write = write
        self._chunk_bytes = chunk_bytes
        self._parts: list[str] = []
        self._size = 0

    def add(self, row: str) -> None:
        self._parts.append(row)
        self._size += len(row)
        if self._size >= self._chunk_bytes:
            self.flush()

    def flush(self) -> None:
        if not self._parts:
            return
        self._write("".join(self._parts))
        self._parts.clear()
        self._size = 0


def normalize_code(raw_code: str) -> tuple[str, str]:
    match = CODE_PATTERN.fullmatch(raw_code.strip())
    if match is None:
        raise ValueError(f"unsupported stock code: {raw_code!r}")
    market = match.group(1).lower()
    symbol = f"{match.group(2)}.{MARKET_SUFFIX[market]}"
    return f"CN:SPOT:{symbol}", symbol


def load_as_of(data_dir: Path, override: str | None) -> str:
    if override:
        return normalize_instant(override)

    timestamp_path = data_dir / "timestamp.txt"
    try:
        raw = timestamp_path.read_text(encoding="ascii").strip()
        collected_at = raw.split(",", 1)[1].strip()
        parsed = datetime.strptime(collected_at, "%Y-%m-%d %H:%M:%S")
    except (OSError, IndexError, ValueError) as exc:
        raise ValueError(f"invalid {timestamp_path}: {exc}") from exc
    return parsed.replace(tzinfo=SHANGHAI).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_instant(raw: str) -> str:
    value = raw.strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("--as-of must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def business_days_between(start: date, end: date) -> int:
    """Count Monday-Friday dates strictly after start and through end."""
    if end <= start:
        return 0
    current = start + timedelta(days=1)
    count = 0
    while current <= end:
        if current.weekday() < 5:
            count += 1
        current += timedelta(days=1)
    return count


def csv_files(data_dir: Path) -> list[Path]:
    files = sorted(data_dir.glob("*.csv"))
    if not files:
        raise ValueError(f"no CSV files found in {data_dir}")
    return files


def scan_csv_file(
    path: Path,
    as_of: str,
    emit_candle: Callable[[str], None],
    *,
    from_date: date | None = None,
    source_label: str = "CSV_IMPORT",
) -> ScanResult:
    expected_code = path.stem.lower()
    instrument_id, symbol = normalize_code(expected_code)

    candle_count = 0
    skipped_count = 0
    repaired_count = 0
    first_date = ""
    last_date = ""
    latest_name = ""
    latest_name_date = ""
    seen_dates: set[str] = set()
    source_candle_count = 0

    with path.open("r", encoding="gb18030", newline="") as source:
        reader = csv.reader(source)
        header_line = 0
        for line_number, row in enumerate(reader, start=1):
            if tuple(value.strip() for value in row) == EXPECTED_HEADERS:
                header_line = line_number
                break
            if line_number >= 5:
                break
        if header_line == 0:
            raise ValueError(f"{path}: expected CSV header not found in the first 5 lines")

        for line_number, row in enumerate(reader, start=header_line + 1):
            if not row or all(not value.strip() for value in row):
                continue
            if len(row) != len(EXPECTED_HEADERS):
                raise ValueError(
                    f"{path}:{line_number}: expected {len(EXPECTED_HEADERS)} columns, got {len(row)}"
                )

            raw_code = row[0].strip().lower()
            if raw_code != expected_code:
                raise ValueError(
                    f"{path}:{line_number}: code {raw_code!r} does not match filename {expected_code!r}"
                )

            trade_date = row[2].strip()
            try:
                parsed_trade_date = date.fromisoformat(trade_date)
            except ValueError as exc:
                raise ValueError(f"{path}:{line_number}: invalid trade date {trade_date!r}") from exc
            if trade_date in seen_dates:
                raise ValueError(f"{path}:{line_number}: duplicate trade date {trade_date}")
            seen_dates.add(trade_date)

            name = row[1].strip()
            # 供应商可能对停牌/退市标的返回空名称；跳过名称更新，不中断导入
            if name and trade_date >= latest_name_date:
                latest_name = name
                latest_name_date = trade_date

            if from_date is not None and parsed_trade_date < from_date:
                continue

            ohlc = [row[index].strip() for index in (3, 4, 5, 6)]
            if not any(ohlc):
                skipped_count += 1
                continue
            if any(not value for value in ohlc):
                fallback = ohlc[3] or ohlc[0] or ohlc[1] or ohlc[2]
                ohlc = [value or fallback for value in ohlc]
                repaired_count += 1
            volume = row[8].strip()
            if not volume:
                volume = "0"
                repaired_count += 1
            numeric_values = [*ohlc, volume]
            if any(NUMBER_PATTERN.fullmatch(value) is None for value in numeric_values):
                raise ValueError(f"{path}:{line_number}: invalid OHLCV value")

            try:
                open_value, high_value, low_value, close_value, volume_value = (
                    Decimal(value) for value in numeric_values
                )
            except InvalidOperation as exc:
                raise ValueError(f"{path}:{line_number}: invalid OHLCV value") from exc
            if min(open_value, high_value, low_value, close_value) <= 0 or volume_value < 0:
                raise ValueError(f"{path}:{line_number}: inconsistent OHLCV value")

            expected_high = max(open_value, high_value, low_value, close_value)
            expected_low = min(open_value, high_value, low_value, close_value)
            if high_value != expected_high or low_value != expected_low:
                ohlc[1] = str(expected_high)
                ohlc[2] = str(expected_low)
                numeric_values = [*ohlc, volume]
                repaired_count += 1

            open_price, high, low, close, volume = numeric_values
            emit_candle(
                f"{instrument_id}\tCN\t1d\t{trade_date}T00:00:00Z\t"
                f"{open_price}\t{high}\t{low}\t{close}\t{volume}\t{source_label}\t{as_of}\n"
            )
            candle_count += 1
            source_candle_count += 1
            if not first_date or trade_date < first_date:
                first_date = trade_date
            if not last_date or trade_date > last_date:
                last_date = trade_date

    # 供应商可能对未上市/长期停牌标的只给表头不给数据行；返回 0 根 K 线，
    # 由 scan_all 汇总（全局 0 根才视为抓取失败），不再单文件中断
    return ScanResult(
        instrument=InstrumentRow(instrument_id, symbol, latest_name),
        candle_count=candle_count,
        skipped_count=skipped_count,
        repaired_count=repaired_count,
        first_date=first_date,
        last_date=last_date,
    )


def scan_all(
    files: Iterable[Path],
    as_of: str,
    emit_candle: Callable[[str], None],
    *,
    from_date: date | None = None,
    source_label: str = "CSV_IMPORT",
) -> tuple[list[InstrumentRow], int, int, int, str, str]:
    instruments: list[InstrumentRow] = []
    candle_count = 0
    skipped_count = 0
    repaired_count = 0
    first_date = ""
    last_date = ""
    started = time.monotonic()
    file_list = list(files)

    for index, path in enumerate(file_list, start=1):
        result = scan_csv_file(
            path,
            as_of,
            emit_candle,
            from_date=from_date,
            source_label=source_label,
        )
        instruments.append(result.instrument)
        candle_count += result.candle_count
        skipped_count += result.skipped_count
        repaired_count += result.repaired_count
        if result.first_date and (not first_date or result.first_date < first_date):
            first_date = result.first_date
        if result.last_date and (not last_date or result.last_date > last_date):
            last_date = result.last_date
        if index % 250 == 0 or index == len(file_list):
            elapsed = time.monotonic() - started
            print(
                f"processed {index:,}/{len(file_list):,} files, "
                f"{candle_count:,} candles, {skipped_count:,} skipped, "
                f"{repaired_count:,} repaired ({elapsed:.1f}s)",
                flush=True,
            )
    return instruments, candle_count, skipped_count, repaired_count, first_date, last_date


def dry_run(
    files: list[Path], as_of: str, from_date: date | None = None
) -> tuple[int, int, int, int, str, str]:
    instruments, candle_count, skipped_count, repaired_count, first_date, last_date = scan_all(
        files, as_of, lambda _row: None, from_date=from_date
    )
    if candle_count == 0:
        raise ValueError("source contains no candle rows across all files; fetch may be broken")
    return (
        len(instruments),
        candle_count,
        skipped_count,
        repaired_count,
        first_date,
        last_date,
    )


def import_database(
    database_url: str, files: list[Path], as_of: str
) -> tuple[int, int, int, int, str, str]:
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError(
            "psycopg is required for database import; install runtime/python dependencies"
        ) from exc

    with psycopg.connect(database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL synchronous_commit = OFF")
            cursor.execute("SET LOCAL maintenance_work_mem = '1GB'")
            cursor.execute(
                "TRUNCATE TABLE indicator_series, instrument_categories, candles, instruments "
                "RESTART IDENTITY"
            )
            cursor.execute(
                "ALTER TABLE candles DROP CONSTRAINT "
                "candles_instrument_id_venue_interval_open_time_key"
            )
            cursor.execute("DROP INDEX idx_candles_lookup")

            copy_sql = (
                "COPY candles "
                "(instrument_id, venue, interval, open_time, open, high, low, close, volume, source, as_of) "
                "FROM STDIN"
            )
            with cursor.copy(copy_sql) as copy:
                buffer = CopyBuffer(copy.write)
                (
                    instruments,
                    candle_count,
                    skipped_count,
                    repaired_count,
                    first_date,
                    last_date,
                ) = scan_all(files, as_of, buffer.add)
                buffer.flush()

            with cursor.copy(
                "COPY instruments "
                "(instrument_id, asset_class, venue, symbol, name, base_currency, "
                "quote_currency, product_type, status) FROM STDIN"
            ) as copy:
                for instrument in instruments:
                    copy.write_row(
                        (
                            instrument.instrument_id,
                            "CN_STOCK",
                            "CN",
                            instrument.symbol,
                            instrument.name or instrument.symbol,
                            None,
                            "CNY",
                            "SPOT",
                            "ACTIVE",
                        )
                    )

            cursor.execute(
                "ALTER TABLE candles ADD CONSTRAINT "
                "candles_instrument_id_venue_interval_open_time_key "
                "UNIQUE (instrument_id, venue, interval, open_time)"
            )
            cursor.execute(
                "CREATE INDEX idx_candles_lookup "
                "ON candles (instrument_id, venue, interval, open_time DESC)"
            )

    with psycopg.connect(database_url, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE instruments")
            cursor.execute("ANALYZE candles")

    return (
        len(instruments),
        candle_count,
        skipped_count,
        repaired_count,
        first_date,
        last_date,
    )


def _require_sync_table(cursor: object) -> None:
    cursor.execute("SELECT to_regclass('public.cn_marketdata_sync_runs')")
    if cursor.fetchone()[0] is None:
        raise RuntimeError(
            "cn_marketdata_sync_runs is missing; apply Flyway V19 before incremental import"
        )


def _latest_imported_date(cursor: object) -> date | None:
    cursor.execute(
        """
        SELECT (MAX(c.open_time) AT TIME ZONE 'UTC')::date
        FROM candles c
        JOIN instruments i USING (instrument_id)
        WHERE i.asset_class = 'CN_STOCK'
          AND c.venue = 'CN'
          AND c.interval = '1d'
          AND c.source <> 'TEST'
        """
    )
    return cursor.fetchone()[0]


def import_incremental_database(
    database_url: str,
    files: list[Path],
    as_of: str,
    *,
    from_date_override: date | None = None,
    lookback_days: int = 7,
    max_source_lag_business_days: int | None = None,
    provider: str = "VENDOR_CSV",
    candle_source: str = "CN_VENDOR_CSV",
) -> IncrementResult:
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError(
            "psycopg is required for database import; install runtime/python dependencies"
        ) from exc

    run_id = str(uuid.uuid4())
    with psycopg.connect(database_url, autocommit=True) as audit_connection:
        with audit_connection.cursor() as cursor:
            _require_sync_table(cursor)
            latest_date = _latest_imported_date(cursor)
            if from_date_override is not None:
                from_date = from_date_override
                mode = "BACKFILL"
            elif latest_date is not None:
                from_date = latest_date - timedelta(days=lookback_days)
                mode = "INCREMENTAL"
            else:
                from_date = date.min
                mode = "BACKFILL"
            cursor.execute(
                """
                INSERT INTO cn_marketdata_sync_runs (
                    run_id, provider, mode, status, requested_from, source_as_of
                ) VALUES (%s, %s, %s, 'RUNNING', %s, %s)
                """,
                (run_id, provider, mode, from_date, as_of),
            )

    try:
        with psycopg.connect(database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL synchronous_commit = OFF")
                cursor.execute(
                    """
                    CREATE TEMP TABLE cn_candles_stage (
                        instrument_id VARCHAR(64) NOT NULL,
                        venue VARCHAR(32) NOT NULL,
                        interval VARCHAR(16) NOT NULL,
                        open_time TIMESTAMPTZ NOT NULL,
                        open NUMERIC(36,18) NOT NULL,
                        high NUMERIC(36,18) NOT NULL,
                        low NUMERIC(36,18) NOT NULL,
                        close NUMERIC(36,18) NOT NULL,
                        volume NUMERIC(36,18) NOT NULL,
                        source VARCHAR(64) NOT NULL,
                        as_of TIMESTAMPTZ NOT NULL,
                        PRIMARY KEY (instrument_id, venue, interval, open_time)
                    ) ON COMMIT DROP
                    """
                )
                with cursor.copy(
                    """
                    COPY cn_candles_stage (
                        instrument_id, venue, interval, open_time, open, high, low,
                        close, volume, source, as_of
                    ) FROM STDIN
                    """
                ) as copy:
                    buffer = CopyBuffer(copy.write)
                    (
                        instruments,
                        candle_count,
                        skipped_count,
                        repaired_count,
                        first_date,
                        last_date,
                    ) = scan_all(
                        files,
                        as_of,
                        buffer.add,
                        from_date=from_date,
                        source_label=candle_source,
                    )
                    buffer.flush()

                if candle_count == 0:
                    raise ValueError(
                        "source contains no candle rows across all files; fetch may be broken"
                    )

                if (
                    max_source_lag_business_days is not None
                    and last_date
                    and business_days_between(
                        date.fromisoformat(last_date), datetime.now(SHANGHAI).date()
                    )
                    > max_source_lag_business_days
                ):
                    raise ValueError(
                        f"source latest trade date {last_date} is older than "
                        f"{max_source_lag_business_days} business days"
                    )

                cursor.execute(
                    """
                    CREATE TEMP TABLE cn_instruments_stage (
                        instrument_id VARCHAR(64) PRIMARY KEY,
                        symbol VARCHAR(64) NOT NULL,
                        name VARCHAR(128)
                    ) ON COMMIT DROP
                    """
                )
                with cursor.copy(
                    "COPY cn_instruments_stage (instrument_id, symbol, name) FROM STDIN"
                ) as copy:
                    for instrument in instruments:
                        copy.write_row(
                            (instrument.instrument_id, instrument.symbol, instrument.name or None)
                        )

                cursor.execute(
                    """
                    INSERT INTO instruments (
                        instrument_id, asset_class, venue, symbol, name,
                        quote_currency, product_type, status
                    )
                    SELECT instrument_id, 'CN_STOCK', 'CN', symbol,
                           COALESCE(name, symbol),
                           'CNY', 'SPOT', 'ACTIVE'
                    FROM cn_instruments_stage
                    ON CONFLICT (instrument_id) DO UPDATE SET
                        symbol = EXCLUDED.symbol,
                        name = COALESCE(EXCLUDED.name, instruments.name),
                        updated_at = NOW()
                    WHERE instruments.symbol IS DISTINCT FROM EXCLUDED.symbol
                       OR (EXCLUDED.name IS NOT NULL
                           AND instruments.name IS DISTINCT FROM EXCLUDED.name)
                    """
                )

                cursor.execute(
                    """
                    CREATE TEMP TABLE cn_candles_changed ON COMMIT DROP AS
                    SELECT s.*, c.id IS NULL AS inserted
                    FROM cn_candles_stage s
                    LEFT JOIN candles c
                      ON c.instrument_id = s.instrument_id
                     AND c.venue = s.venue
                     AND c.interval = s.interval
                     AND c.open_time = s.open_time
                    WHERE c.id IS NULL
                       OR (c.open, c.high, c.low, c.close, c.volume)
                          IS DISTINCT FROM
                          (s.open, s.high, s.low, s.close, s.volume)
                    """
                )
                cursor.execute(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE inserted),
                        COUNT(*) FILTER (WHERE NOT inserted)
                    FROM cn_candles_changed
                    """
                )
                inserted_count, updated_count = cursor.fetchone()
                unchanged_count = candle_count - inserted_count - updated_count

                cursor.execute(
                    """
                    WITH source_days AS (
                        SELECT DISTINCT (open_time AT TIME ZONE 'UTC')::date AS trade_date
                        FROM cn_candles_stage
                    ), received AS (
                        SELECT (open_time AT TIME ZONE 'UTC')::date AS trade_date,
                               COUNT(DISTINCT instrument_id)::int AS received_symbols
                        FROM cn_candles_stage
                        GROUP BY 1
                    ), expected AS (
                        SELECT COUNT(*)::int AS expected_symbols FROM cn_instruments_stage
                    )
                    INSERT INTO cn_market_sessions (
                        trade_date, provider, status, expected_symbols, received_symbols,
                        missing_symbols, source_as_of, last_run_id, updated_at
                    )
                    SELECT d.trade_date, %s,
                           CASE WHEN r.received_symbols = e.expected_symbols
                                THEN 'COMPLETE' ELSE 'PARTIAL' END,
                           e.expected_symbols, r.received_symbols,
                           e.expected_symbols - r.received_symbols, %s, %s, NOW()
                    FROM source_days d
                    JOIN received r USING (trade_date)
                    CROSS JOIN expected e
                    ON CONFLICT (trade_date) DO UPDATE SET
                        provider = EXCLUDED.provider,
                        status = EXCLUDED.status,
                        expected_symbols = EXCLUDED.expected_symbols,
                        received_symbols = EXCLUDED.received_symbols,
                        missing_symbols = EXCLUDED.missing_symbols,
                        source_as_of = EXCLUDED.source_as_of,
                        last_run_id = EXCLUDED.last_run_id,
                        updated_at = NOW()
                    """,
                    (provider, as_of, run_id),
                )
                cursor.execute(
                    """
                    INSERT INTO cn_marketdata_sync_missing (
                        run_id, trade_date, instrument_id, reason
                    )
                    SELECT %s, d.trade_date, i.instrument_id, 'NOT_IN_SOURCE_DATE'
                    FROM (
                        SELECT DISTINCT (open_time AT TIME ZONE 'UTC')::date AS trade_date
                        FROM cn_candles_stage
                    ) d
                    CROSS JOIN cn_instruments_stage i
                    WHERE NOT EXISTS (
                        SELECT 1
                        FROM cn_candles_stage s
                        WHERE s.instrument_id = i.instrument_id
                          AND (s.open_time AT TIME ZONE 'UTC')::date = d.trade_date
                    )
                    ON CONFLICT DO NOTHING
                    """,
                    (run_id,),
                )
                cursor.execute(
                    "SELECT COUNT(*) FROM cn_marketdata_sync_missing WHERE run_id = %s",
                    (run_id,),
                )
                missing_count = cursor.fetchone()[0]

                cursor.execute(
                    """
                    INSERT INTO candles (
                        instrument_id, venue, interval, open_time, open, high, low,
                        close, volume, source, as_of
                    )
                    SELECT instrument_id, venue, interval, open_time, open, high, low,
                           close, volume, source, as_of
                    FROM cn_candles_stage
                    ON CONFLICT (instrument_id, venue, interval, open_time) DO UPDATE SET
                        open = EXCLUDED.open,
                        high = EXCLUDED.high,
                        low = EXCLUDED.low,
                        close = EXCLUDED.close,
                        volume = EXCLUDED.volume,
                        source = EXCLUDED.source,
                        as_of = EXCLUDED.as_of
                    WHERE (candles.open, candles.high, candles.low, candles.close, candles.volume)
                          IS DISTINCT FROM
                          (EXCLUDED.open, EXCLUDED.high, EXCLUDED.low,
                           EXCLUDED.close, EXCLUDED.volume)
                    """
                )

                cursor.execute(
                    """
                    SELECT pg_notify(
                        'candle_updated',
                        json_build_object(
                            'instrumentId', instrument_id,
                            'interval', interval,
                            'openTime', to_char(
                                open_time AT TIME ZONE 'UTC',
                                'YYYY-MM-DD"T"HH24:MI:SS"Z"'
                            )
                        )::text
                    )
                    FROM cn_candles_changed
                    """
                )

        with psycopg.connect(database_url, autocommit=True) as audit_connection:
            with audit_connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE cn_marketdata_sync_runs
                    SET status = 'SUCCEEDED', requested_to = %s,
                        instrument_count = %s, staged_bars = %s,
                        inserted_bars = %s, updated_bars = %s, unchanged_bars = %s,
                        missing_symbols = %s,
                        skipped_rows = %s, repaired_rows = %s,
                        finished_at = NOW()
                    WHERE run_id = %s
                    """,
                    (
                        last_date or None,
                        len(instruments),
                        candle_count,
                        inserted_count,
                        updated_count,
                        unchanged_count,
                        missing_count,
                        skipped_count,
                        repaired_count,
                        run_id,
                    ),
                )
        return IncrementResult(
            len(instruments),
            candle_count,
            skipped_count,
            repaired_count,
            first_date,
            last_date,
            inserted_count,
            updated_count,
            unchanged_count,
            missing_count,
            run_id,
        )
    except Exception as exc:
        with psycopg.connect(database_url, autocommit=True) as audit_connection:
            with audit_connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE cn_marketdata_sync_runs
                    SET status = 'FAILED', error_message = %s, finished_at = NOW()
                    WHERE run_id = %s
                    """,
                    (str(exc)[:4000], run_id),
                )
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path, help="directory containing stock CSV files")
    parser.add_argument(
        "--database-url",
        default=os.getenv("TRADEPULSE_DATABASE_URL", DEFAULT_DATABASE_URL),
        help="PostgreSQL connection URL (or TRADEPULSE_DATABASE_URL)",
    )
    parser.add_argument("--as-of", help="source collection time; defaults to timestamp.txt")
    parser.add_argument(
        "--from-date",
        type=date.fromisoformat,
        help="incremental backfill start date (YYYY-MM-DD); overrides the DB checkpoint",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=7,
        help="calendar days reread before the latest DB checkpoint (default: 7)",
    )
    parser.add_argument(
        "--max-source-lag-business-days",
        type=int,
        help="fail incremental import when the source latest date is too stale",
    )
    parser.add_argument(
        "--provider",
        default="VENDOR_CSV",
        help="provider label recorded in sync audit (default: VENDOR_CSV)",
    )
    parser.add_argument(
        "--source-label",
        default="CN_VENDOR_CSV",
        help="source label written to changed candle rows (default: CN_VENDOR_CSV)",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="validate and count without DB writes")
    mode.add_argument(
        "--truncate",
        action="store_true",
        help="truncate market data tables and perform the full import",
    )
    mode.add_argument(
        "--incremental",
        action="store_true",
        help="stage and upsert only recent rows without deleting existing data",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    data_dir = args.data_dir.expanduser().resolve()
    try:
        files = csv_files(data_dir)
        as_of = load_as_of(data_dir, args.as_of)
        print(f"source={data_dir}")
        print(f"files={len(files):,}, as_of={as_of}")
        started = time.monotonic()
        if args.lookback_days < 0:
            raise ValueError("--lookback-days must be non-negative")
        if args.dry_run:
            result = dry_run(files, as_of, args.from_date)
            action = "validated"
        elif args.incremental:
            result = import_incremental_database(
                args.database_url,
                files,
                as_of,
                from_date_override=args.from_date,
                lookback_days=args.lookback_days,
                max_source_lag_business_days=args.max_source_lag_business_days,
                provider=args.provider,
                candle_source=args.source_label,
            )
            elapsed = time.monotonic() - started
            print(
                f"incremented run_id={result.run_id}, "
                f"instruments={result.instrument_count:,}, staged={result.candle_count:,}, "
                f"inserted={result.inserted_count:,}, updated={result.updated_count:,}, "
                f"unchanged={result.unchanged_count:,}, missing={result.missing_count:,}, "
                f"skipped={result.skipped_count:,}, "
                f"repaired={result.repaired_count:,}, "
                f"dates={result.first_date or '-'}..{result.last_date or '-'}, "
                f"elapsed={elapsed:.1f}s"
            )
            return 0
        else:
            result = import_database(args.database_url, files, as_of)
            action = "imported"
        (
            instrument_count,
            candle_count,
            skipped_count,
            repaired_count,
            first_date,
            last_date,
        ) = result
        elapsed = time.monotonic() - started
        print(
            f"{action} instruments={instrument_count:,}, candles={candle_count:,}, "
            f"skipped={skipped_count:,}, repaired={repaired_count:,}, "
            f"dates={first_date}..{last_date}, elapsed={elapsed:.1f}s"
        )
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
