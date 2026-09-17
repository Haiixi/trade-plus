from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path
import sys

import pytest


SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "import_cn_stock_data.py"
SPEC = importlib.util.spec_from_file_location("import_cn_stock_data", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_normalize_code_supports_all_cn_markets():
    assert MODULE.normalize_code("sh600000") == ("CN:SPOT:600000.SH", "600000.SH")
    assert MODULE.normalize_code("sz000001") == ("CN:SPOT:000001.SZ", "000001.SZ")
    assert MODULE.normalize_code("bj920000") == ("CN:SPOT:920000.BJ", "920000.BJ")


def test_business_days_between_excludes_weekends():
    assert MODULE.business_days_between(date(2026, 8, 7), date(2026, 8, 10)) == 1
    assert MODULE.business_days_between(date(2026, 8, 10), date(2026, 8, 10)) == 0


def test_scan_csv_file_maps_vendor_rows(tmp_path):
    source = tmp_path / "bj920000.csv"
    source.write_text(
        "仅供测试，忽略此行\n"
        "股票代码,股票名称,交易日期,开盘价,最高价,最低价,收盘价,前收盘价,成交量,成交额,流通市值,总市值\n"
        "bj920000,XD安徽凤,2026-08-04,13.9,14.39,13.9,14.39,14.19,1643570.0,23286354.88,828776580.75,1319275200.0\n"
        "bj920000,安徽凤凰,2026-08-05,14.5,15.16,14.2,14.46,14.39,3295151.0,48545294.55,832808155.5,1325692800.0\n",
        encoding="gb18030",
    )
    emitted: list[str] = []

    result = MODULE.scan_csv_file(source, "2026-08-05T10:30:37Z", emitted.append)

    assert result.instrument == MODULE.InstrumentRow(
        "CN:SPOT:920000.BJ", "920000.BJ", "安徽凤凰"
    )
    assert result.candle_count == 2
    assert result.skipped_count == 0
    assert result.repaired_count == 0
    assert result.first_date == "2026-08-04"
    assert result.last_date == "2026-08-05"
    assert emitted[-1] == (
        "CN:SPOT:920000.BJ\tCN\t1d\t2026-08-05T00:00:00Z\t"
        "14.5\t15.16\t14.2\t14.46\t3295151.0\tCSV_IMPORT\t2026-08-05T10:30:37Z\n"
    )


def test_scan_csv_file_rejects_filename_code_mismatch(tmp_path):
    source = tmp_path / "sh600000.csv"
    source.write_text(
        "股票代码,股票名称,交易日期,开盘价,最高价,最低价,收盘价,前收盘价,成交量,成交额,流通市值,总市值\n"
        "sz000001,平安银行,2026-08-05,10,11,9,10.5,10,100,1000,10000,20000\n",
        encoding="gb18030",
    )

    with pytest.raises(ValueError, match="does not match filename"):
        MODULE.scan_csv_file(source, "2026-08-05T10:30:37Z", lambda _row: None)


def test_scan_csv_file_repairs_partial_rows_and_skips_rows_without_prices(tmp_path):
    source = tmp_path / "sh600625.csv"
    source.write_text(
        "股票代码,股票名称,交易日期,开盘价,最高价,最低价,收盘价,前收盘价,成交量,成交额,流通市值,总市值\n"
        "sh600625,PT水仙,2001-03-02,,6.25,6.25,6.25,0,747800,4673750,109683200,790006250\n"
        "sh600625,PT水仙,2001-03-09,,,,,,100,1000,10000,20000\n"
        "sh600625,PT水仙,2001-03-16,6.56,6.56,6.56,6.56,6.25,,0,10000,20000\n",
        encoding="gb18030",
    )
    emitted: list[str] = []

    result = MODULE.scan_csv_file(source, "2026-08-05T10:30:37Z", emitted.append)

    assert result.candle_count == 2
    assert result.skipped_count == 1
    assert result.repaired_count == 2
    assert "\t6.25\t6.25\t6.25\t6.25\t747800\t" in emitted[0]
    assert "\t6.56\t6.56\t6.56\t6.56\t0\t" in emitted[1]


def test_scan_csv_file_incremental_filter_and_source(tmp_path):
    source = tmp_path / "sz000001.csv"
    source.write_text(
        "股票代码,股票名称,交易日期,开盘价,最高价,最低价,收盘价,前收盘价,成交量,成交额,流通市值,总市值\n"
        "sz000001,平安银行,2026-08-04,10,11,9,10.5,10,100,1000,10000,20000\n"
        "sz000001,平安银行,2026-08-05,10.5,11.5,10,11,10.5,200,2000,10000,20000\n",
        encoding="gb18030",
    )
    emitted: list[str] = []

    result = MODULE.scan_csv_file(
        source,
        "2026-08-05T10:30:37Z",
        emitted.append,
        from_date=date(2026, 8, 5),
        source_label="CN_VENDOR_CSV",
    )

    assert result.candle_count == 1
    assert result.first_date == "2026-08-05"
    assert result.last_date == "2026-08-05"
    assert "\tCN_VENDOR_CSV\t" in emitted[0]


def test_scan_csv_file_repairs_high_low_envelope(tmp_path):
    source = tmp_path / "sh600000.csv"
    source.write_text(
        "股票代码,股票名称,交易日期,开盘价,最高价,最低价,收盘价,前收盘价,成交量,成交额,流通市值,总市值\n"
        "sh600000,浦发银行,2026-08-05,10,9,8,10.5,10,100,1000,10000,20000\n",
        encoding="gb18030",
    )

    emitted: list[str] = []
    result = MODULE.scan_csv_file(
        source, "2026-08-05T10:30:37Z", emitted.append
    )

    assert result.repaired_count == 1
    assert "\t10\t10.5\t8\t10.5\t100\t" in emitted[0]


def test_scan_csv_file_rejects_negative_volume(tmp_path):
    source = tmp_path / "sh600000.csv"
    source.write_text(
        "股票代码,股票名称,交易日期,开盘价,最高价,最低价,收盘价,前收盘价,成交量,成交额,流通市值,总市值\n"
        "sh600000,浦发银行,2026-08-05,10,11,8,10.5,10,-1,1000,10000,20000\n",
        encoding="gb18030",
    )

    with pytest.raises(ValueError, match="inconsistent OHLCV"):
        MODULE.scan_csv_file(source, "2026-08-05T10:30:37Z", lambda _row: None)


def test_scan_csv_file_tolerates_blank_stock_name(tmp_path):
    source = tmp_path / "sh600929.csv"
    source.write_text(
        "股票代码,股票名称,交易日期,开盘价,最高价,最低价,收盘价,前收盘价,成交量,成交额,流通市值,总市值\n"
        "sh600929,浙江东日,2026-08-04,6.64,6.64,6.09,6.35,6.40,130023135,,,\n"
        "sh600929,,2026-08-05,5.99,6.03,5.72,5.72,6.35,32088300,,,\n",
        encoding="gb18030",
    )
    emitted: list[str] = []

    result = MODULE.scan_csv_file(source, "2026-08-05T16:10:21Z", emitted.append)

    # 空名称行不中断导入，且不覆盖此前解析到的非空名称
    assert result.instrument == MODULE.InstrumentRow(
        "CN:SPOT:600929.SH", "600929.SH", "浙江东日"
    )
    assert result.candle_count == 2
    assert result.last_date == "2026-08-05"


def test_scan_csv_file_all_names_blank_falls_back_at_upsert(tmp_path):
    source = tmp_path / "sh600929.csv"
    source.write_text(
        "股票代码,股票名称,交易日期,开盘价,最高价,最低价,收盘价,前收盘价,成交量,成交额,流通市值,总市值\n"
        "sh600929,,2026-08-05,5.99,6.03,5.72,5.72,6.35,32088300,,,\n",
        encoding="gb18030",
    )
    emitted: list[str] = []

    result = MODULE.scan_csv_file(source, "2026-08-05T16:10:21Z", emitted.append)

    # 全文件空名称时 InstrumentRow.name 为空串，由 upsert 侧回退（symbol 兜底 / 保留库中旧名）
    assert result.instrument.name == ""
    assert result.candle_count == 1
