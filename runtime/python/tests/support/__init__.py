"""测试辅助包：把 scripts/e2e 加入 sys.path，便于导入本地假服务。"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPTS_E2E = REPO_ROOT / "scripts" / "e2e"
if str(SCRIPTS_E2E) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_E2E))


def load_fake_deepcoin():
    """导入 scripts/e2e/deepcoin_fake_server.py 模块。"""
    import deepcoin_fake_server  # type: ignore[import-not-found]

    return deepcoin_fake_server


__all__ = ["REPO_ROOT", "SCRIPTS_E2E", "load_fake_deepcoin"]
