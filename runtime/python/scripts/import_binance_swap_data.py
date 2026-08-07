#!/usr/bin/env python3
"""Import Binance USDT-margined swap hourly candles from a CSV ZIP archive."""

from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable


EXPECTED_HEADERS = (
    "candle_begin_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "quote_volume",
    "trade_num",
    "taker_buy_base_asset_volume",
    "taker_buy_quote_asset_volume",
    "Spread",
    "symbol",
    "avg_price_1m",
    "avg_price_5m",
    "fundingRate",
)
NUMBER_PATTERN = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
DATE_PATTERN = re.compile(r"(20\d{2}-\d{2}-\d{2})")
DEFAULT_DATABASE_URL = "postgresql://tradepulse:tradepulse@localhost:5432/tradepulse"
DEFAULT_CHUNK_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class InstrumentRow:
    instrument_id: str
    symbol: str
    base_currency: str
    quote_currency: str | None


@dataclass(frozen=True)
class ScanResult:
    instruments: tuple[InstrumentRow, ...]
    candle_count: int
    skipped_count: int
    repaired_count: int
    first_time: str
    last_time: str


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
        if self._parts:
            self._write("".join(self._parts))
            self._parts.clear()
            self._size = 0


def normalize_symbol(raw_symbol: str) -> InstrumentRow:
    """Build an instrument while preserving distinct vendor contract symbols."""
    symbol = raw_symbol.strip().upper()
    if not symbol or any(ch.isspace() for ch in symbol):
        raise ValueError(f"invalid Binance symbol: {raw_symbol!r}")
    for quote in ("USDT", "USDC", "BUSD", "BTC", "ETH", "BNB"):
        if symbol.endswith(quote) and len(symbol) > len(quote):
            base = symbol[: -len(quote)].removesuffix("-")
            return InstrumentRow(f"BINANCE:SWAP:{symbol}", symbol, base, quote)
    return InstrumentRow(f"BINANCE:SWAP:{symbol}", symbol, symbol, None)


def normalize_instant(raw: str) -> str:
    value = raw.strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("--as-of must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def load_as_of(archive: Path, override: str | None) -> str:
    if override:
        return normalize_instant(override)
    match = DATE_PATTERN.search(archive.name)
    if not match:
        raise ValueError("cannot infer source date from archive name; pass --as-of")
    return f"{match.group(1)}T00:00:00Z"


def csv_members(archive: Path) -> list[zipfile.ZipInfo]:
    with zipfile.ZipFile(archive) as source:
        members = [info for info in source.infolist() if info.filename.lower().endswith(".csv")]
    if not members:
        raise ValueError(f"no CSV files found in {archive}")
    return sorted(members, key=lambda info: info.filename)


def scan_member(
    source: zipfile.ZipFile,
    member: zipfile.ZipInfo,
    as_of: str,
    emit_candle: Callable[[str], None],
) -> ScanResult:
    candle_count = skipped_count = repaired_count = 0
    first_time = last_time = ""
    instrument: InstrumentRow | None = None
    seen_times: set[str] = set()

    with source.open(member) as binary:
        with open_text(binary) as text_stream:
            reader = csv.reader(text_stream)
            header_line = 0
            for line_number, row in enumerate(reader, start=1):
                if tuple(value.strip() for value in row) == EXPECTED_HEADERS:
                    header_line = line_number
                    break
                if line_number >= 5:
                    break
            if header_line == 0:
                raise ValueError(f"{member.filename}: expected CSV header not found in first 5 lines")

            for line_number, row in enumerate(reader, start=header_line + 1):
                if not row or all(not value.strip() for value in row):
                    continue
                if len(row) != len(EXPECTED_HEADERS):
                    raise ValueError(
                        f"{member.filename}:{line_number}: expected {len(EXPECTED_HEADERS)} columns, got {len(row)}"
                    )
                raw_time, raw_symbol = row[0].strip(), row[11].strip()
                try:
                    parsed_time = datetime.strptime(raw_time, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                except ValueError as exc:
                    raise ValueError(f"{member.filename}:{line_number}: invalid candle time {raw_time!r}") from exc
                open_time = parsed_time.isoformat().replace("+00:00", "Z")
                if open_time in seen_times:
                    raise ValueError(f"{member.filename}:{line_number}: duplicate candle time {raw_time}")
                seen_times.add(open_time)

                current = normalize_symbol(raw_symbol)
                if instrument is None:
                    instrument = current
                elif instrument != current:
                    raise ValueError(f"{member.filename}:{line_number}: symbol changes within file")

                values = [row[index].strip() for index in (1, 2, 3, 4, 5)]
                if not any(values[:4]):
                    skipped_count += 1
                    continue
                if any(not value for value in values[:4]):
                    fallback = next((value for value in reversed(values[:4]) if value), "0")
                    values[:4] = [value or fallback for value in values[:4]]
                    repaired_count += 1
                if not values[4]:
                    values[4] = "0"
                    repaired_count += 1
                if any(NUMBER_PATTERN.fullmatch(value) is None for value in values):
                    raise ValueError(f"{member.filename}:{line_number}: invalid OHLCV value")

                emit_candle(
                    f"{current.instrument_id}\tBINANCE\t1h\t{open_time}\t"
                    f"{values[0]}\t{values[1]}\t{values[2]}\t{values[3]}\t{values[4]}\t"
                    f"BINANCE_CSV\t{as_of}\n"
                )
                candle_count += 1
                if not first_time or open_time < first_time:
                    first_time = open_time
                if not last_time or open_time > last_time:
                    last_time = open_time

    if instrument is None or candle_count == 0:
        raise ValueError(f"{member.filename}: contains no candle rows")
    return ScanResult((instrument,), candle_count, skipped_count, repaired_count, first_time, last_time)


def open_text(binary):
    """The vendor files are GB18030, including the non-ASCII symbols."""
    return io.TextIOWrapper(binary, encoding="gb18030", newline="")


def scan_all(
    archive: Path,
    members: Iterable[zipfile.ZipInfo],
    as_of: str,
    emit_candle: Callable[[str], None],
) -> ScanResult:
    member_list = list(members)
    instruments: list[InstrumentRow] = []
    instrument_ids: set[str] = set()
    counts = [0, 0, 0]
    first_time = last_time = ""
    started = time.monotonic()
    with zipfile.ZipFile(archive) as source:
        for index, member in enumerate(member_list, start=1):
            result = scan_member(source, member, as_of, emit_candle)
            instrument_id = result.instruments[0].instrument_id
            if instrument_id in instrument_ids:
                raise ValueError(f"duplicate instrument after normalization: {instrument_id}")
            instrument_ids.add(instrument_id)
            instruments.extend(result.instruments)
            counts[0] += result.candle_count
            counts[1] += result.skipped_count
            counts[2] += result.repaired_count
            if not first_time or result.first_time < first_time:
                first_time = result.first_time
            if not last_time or result.last_time > last_time:
                last_time = result.last_time
            if index % 100 == 0 or index == len(member_list):
                print(
                    f"processed {index:,}/{len(member_list):,} files, {counts[0]:,} candles "
                    f"({time.monotonic() - started:.1f}s)",
                    flush=True,
                )
    return ScanResult(tuple(instruments), *counts, first_time, last_time)


def import_database(database_url: str, archive: Path, members: list[zipfile.ZipInfo], as_of: str) -> ScanResult:
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required; install runtime/python dependencies") from exc

    with psycopg.connect(database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL synchronous_commit = OFF")
            cursor.execute("SET LOCAL maintenance_work_mem = '1GB'")
            cursor.execute(
                "DELETE FROM indicator_series WHERE instrument_id IN "
                "(SELECT instrument_id FROM instruments WHERE asset_class = 'CRYPTO' "
                "AND venue = 'BINANCE' AND product_type = 'SWAP')"
            )
            cursor.execute(
                "DELETE FROM instrument_categories WHERE instrument_id IN "
                "(SELECT instrument_id FROM instruments WHERE asset_class = 'CRYPTO' "
                "AND venue = 'BINANCE' AND product_type = 'SWAP')"
            )
            cursor.execute(
                "DELETE FROM candles WHERE instrument_id IN "
                "(SELECT instrument_id FROM instruments WHERE asset_class = 'CRYPTO' "
                "AND venue = 'BINANCE' AND product_type = 'SWAP')"
            )
            cursor.execute("DELETE FROM instruments WHERE asset_class = 'CRYPTO' AND venue = 'BINANCE' AND product_type = 'SWAP'")
            cursor.execute("ALTER TABLE candles DROP CONSTRAINT candles_instrument_id_venue_interval_open_time_key")
            cursor.execute("DROP INDEX idx_candles_lookup")

            with cursor.copy(
                "COPY candles (instrument_id, venue, interval, open_time, open, high, low, close, volume, source, as_of) FROM STDIN"
            ) as copy:
                buffer = CopyBuffer(copy.write)
                result = scan_all(archive, members, as_of, buffer.add)
                buffer.flush()

            with cursor.copy(
                "COPY instruments (instrument_id, asset_class, venue, symbol, name, base_currency, quote_currency, product_type, status) FROM STDIN"
            ) as copy:
                for instrument in result.instruments:
                    copy.write_row(
                        (instrument.instrument_id, "CRYPTO", "BINANCE", instrument.symbol, instrument.symbol,
                         instrument.base_currency, instrument.quote_currency, "SWAP", "ACTIVE")
                    )
            cursor.execute(
                "ALTER TABLE candles ADD CONSTRAINT candles_instrument_id_venue_interval_open_time_key "
                "UNIQUE (instrument_id, venue, interval, open_time)"
            )
            cursor.execute("CREATE INDEX idx_candles_lookup ON candles (instrument_id, venue, interval, open_time DESC)")

    with psycopg.connect(database_url, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE instruments")
            cursor.execute("ANALYZE candles")
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Binance swap CSV ZIP archive")
    parser.add_argument("--database-url", default=os.getenv("TRADEPULSE_DATABASE_URL", DEFAULT_DATABASE_URL))
    parser.add_argument("--as-of", help="source collection time; defaults to date in archive name")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="validate and count without DB writes")
    mode.add_argument("--replace", action="store_true", help="replace existing Binance SWAP market data")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    archive = args.archive.expanduser().resolve()
    try:
        if not archive.is_file():
            raise ValueError(f"archive not found: {archive}")
        members = csv_members(archive)
        as_of = load_as_of(archive, args.as_of)
        print(f"source={archive}\nfiles={len(members):,}, as_of={as_of}", flush=True)
        started = time.monotonic()
        result = (
            scan_all(archive, members, as_of, lambda _row: None)
            if args.dry_run
            else import_database(args.database_url, archive, members, as_of)
        )
        action = "validated" if args.dry_run else "imported"
        print(
            f"{action} instruments={len(result.instruments):,}, candles={result.candle_count:,}, "
            f"skipped={result.skipped_count:,}, repaired={result.repaired_count:,}, "
            f"times={result.first_time}..{result.last_time}, elapsed={time.monotonic() - started:.1f}s"
        )
        return 0
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
