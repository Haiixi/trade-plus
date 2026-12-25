from __future__ import annotations

from datetime import date
import importlib.util
import os
from pathlib import Path
import sys

import pytest


SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "sync_cn_sina_data.py"
SPEC = importlib.util.spec_from_file_location("sync_cn_sina_data", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_fetch_from_date_uses_database_checkpoint():
    assert MODULE.fetch_from_date(date(2026, 8, 14), date(2026, 8, 17), 7) == date(
        2026, 8, 7
    )


def test_fetch_from_date_does_not_start_from_future_checkpoint():
    assert MODULE.fetch_from_date(date(2026, 8, 18), date(2026, 8, 17), 7) == date(
        2026, 8, 10
    )


def test_publish_snapshot_replaces_symlink(tmp_path: Path):
    old_snapshot = tmp_path / "old"
    new_snapshot = tmp_path / "new"
    old_snapshot.mkdir()
    new_snapshot.mkdir()
    current = tmp_path / "current"
    try:
        current.symlink_to(old_snapshot)
    except OSError as ex:
        # Windows 需要 SeCreateSymbolicLinkPrivilege（管理员或开发者模式）；
        # 与产品代码无关，跳过而不是把环境限制记成失败。
        pytest.skip(f"symlinks unavailable on this host: {ex}")

    MODULE.publish_snapshot(new_snapshot, current)

    assert current.is_symlink()
    assert current.resolve() == new_snapshot


def test_publish_snapshot_refuses_real_directory(tmp_path: Path):
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    current = tmp_path / "current"
    current.mkdir()

    with pytest.raises(ValueError, match="not a symlink"):
        MODULE.publish_snapshot(snapshot, current)

    assert os.path.samefile(current, tmp_path / "current")
