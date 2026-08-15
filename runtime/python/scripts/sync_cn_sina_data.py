#!/usr/bin/env python3
"""Fetch a Sina A-share snapshot, import it, and publish it after success."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


DEFAULT_DATABASE_URL = "postgresql://tradepulse:tradepulse@localhost:5432/tradepulse"
DEFAULT_DATA_ROOT = Path("/root/workspace/data")
SHANGHAI = ZoneInfo("Asia/Shanghai")
SCRIPT_DIR = Path(__file__).resolve().parent


def latest_cn_candle_date(database_url: str) -> date | None:
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required to read the CN import checkpoint") from exc

    with psycopg.connect(database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT MAX(c.open_time)::date
                FROM candles c
                JOIN instruments i ON i.instrument_id = c.instrument_id
                WHERE i.asset_class = 'CN_STOCK'
                  AND c.venue = 'CN'
                  AND c.interval = '1d'
                  AND c.source <> 'TEST'
                """
            )
            return cursor.fetchone()[0]


def fetch_from_date(latest_date: date | None, today: date, lookback_days: int) -> date:
    checkpoint = latest_date if latest_date is not None else today
    return min(checkpoint, today) - timedelta(days=lookback_days)


def publish_snapshot(snapshot: Path, current_link: Path) -> None:
    current_link.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(current_link) and not current_link.is_symlink():
        raise ValueError(f"current link exists and is not a symlink: {current_link}")

    temporary_link = current_link.parent / f".{current_link.name}.tmp-{uuid.uuid4().hex}"
    try:
        temporary_link.symlink_to(snapshot)
        os.replace(temporary_link, current_link)
    finally:
        temporary_link.unlink(missing_ok=True)


def run_sync(
    database_url: str,
    data_root: Path,
    current_link: Path,
    *,
    today: date,
    lookback_days: int,
    max_source_lag_business_days: int,
    workers: int,
) -> Path:
    latest_date = latest_cn_candle_date(database_url)
    from_date = fetch_from_date(latest_date, today, lookback_days)
    snapshot = data_root / (
        f"cn-sina-{datetime.now(SHANGHAI):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:8]}"
    )
    data_root.mkdir(parents=True, exist_ok=True)

    print(
        f"Sina sync checkpoint={latest_date or '-'}, "
        f"fetch={from_date}..{today}, snapshot={snapshot}",
        flush=True,
    )
    child_environment = os.environ.copy()
    child_environment["TRADEPULSE_DATABASE_URL"] = database_url
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT_DIR / "fetch_cn_sina_data.py"),
            str(snapshot),
            "--from-date",
            from_date.isoformat(),
            "--to-date",
            today.isoformat(),
            "--workers",
            str(workers),
        ],
        check=True,
        env=child_environment,
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPT_DIR / "import_cn_stock_data.py"),
            str(snapshot),
            "--incremental",
            "--lookback-days",
            str(lookback_days),
            "--max-source-lag-business-days",
            str(max_source_lag_business_days),
            "--provider",
            "SINA",
            "--source-label",
            "SINA_DAILY",
        ],
        check=True,
        env=child_environment,
    )
    publish_snapshot(snapshot, current_link)
    print(f"published current snapshot: {current_link} -> {snapshot}", flush=True)
    return snapshot


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.getenv("TRADEPULSE_DATABASE_URL", DEFAULT_DATABASE_URL),
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path(os.getenv("TRADEPULSE_CN_DATA_ROOT", str(DEFAULT_DATA_ROOT))),
    )
    parser.add_argument("--current-link", type=Path)
    parser.add_argument("--lookback-days", type=int, default=7)
    parser.add_argument("--max-source-lag-business-days", type=int, default=3)
    parser.add_argument("--workers", type=int, default=4)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.lookback_days < 0 or args.max_source_lag_business_days < 0:
            raise ValueError("lookback and source-lag values must be non-negative")
        if args.workers < 1:
            raise ValueError("workers must be positive")
        data_root = args.data_root.expanduser().absolute()
        current_link = (
            args.current_link.expanduser().absolute()
            if args.current_link
            else data_root / "cn-marketdata-current"
        )
        run_sync(
            args.database_url,
            data_root,
            current_link,
            today=datetime.now(SHANGHAI).date(),
            lookback_days=args.lookback_days,
            max_source_lag_business_days=args.max_source_lag_business_days,
            workers=args.workers,
        )
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
