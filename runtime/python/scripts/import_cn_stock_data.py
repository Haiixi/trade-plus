#!/usr/bin/env python3
"""Full-refresh TradePulse CN stock instruments and daily candles from vendor CSV files."""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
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


def csv_files(data_dir: Path) -> list[Path]:
    files = sorted(data_dir.glob("*.csv"))
    if not files:
        raise ValueError(f"no CSV files found in {data_dir}")
    return files


def scan_csv_file(path: Path, as_of: str, emit_candle: Callable[[str], None]) -> ScanResult:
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
                date.fromisoformat(trade_date)
            except ValueError as exc:
                raise ValueError(f"{path}:{line_number}: invalid trade date {trade_date!r}") from exc
            if trade_date in seen_dates:
                raise ValueError(f"{path}:{line_number}: duplicate trade date {trade_date}")
            seen_dates.add(trade_date)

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

            name = row[1].strip()
            if not name:
                raise ValueError(f"{path}:{line_number}: stock name is blank")
            if trade_date >= latest_name_date:
                latest_name = name
                latest_name_date = trade_date

            open_price, high, low, close, volume = numeric_values
            emit_candle(
                f"{instrument_id}\tCN\t1d\t{trade_date}T00:00:00Z\t"
                f"{open_price}\t{high}\t{low}\t{close}\t{volume}\tCSV_IMPORT\t{as_of}\n"
            )
            candle_count += 1
            if not first_date or trade_date < first_date:
                first_date = trade_date
            if not last_date or trade_date > last_date:
                last_date = trade_date

    if candle_count == 0:
        raise ValueError(f"{path}: contains no candle rows")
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
        result = scan_csv_file(path, as_of, emit_candle)
        instruments.append(result.instrument)
        candle_count += result.candle_count
        skipped_count += result.skipped_count
        repaired_count += result.repaired_count
        if not first_date or result.first_date < first_date:
            first_date = result.first_date
        if not last_date or result.last_date > last_date:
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


def dry_run(files: list[Path], as_of: str) -> tuple[int, int, int, int, str, str]:
    instruments, candle_count, skipped_count, repaired_count, first_date, last_date = scan_all(
        files, as_of, lambda _row: None
    )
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
                            instrument.name,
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path, help="directory containing stock CSV files")
    parser.add_argument(
        "--database-url",
        default=os.getenv("TRADEPULSE_DATABASE_URL", DEFAULT_DATABASE_URL),
        help="PostgreSQL connection URL (or TRADEPULSE_DATABASE_URL)",
    )
    parser.add_argument("--as-of", help="source collection time; defaults to timestamp.txt")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="validate and count without DB writes")
    mode.add_argument(
        "--truncate",
        action="store_true",
        help="truncate market data tables and perform the full import",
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
        if args.dry_run:
            result = dry_run(files, as_of)
            action = "validated"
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
