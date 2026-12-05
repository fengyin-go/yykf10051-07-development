"""测试会话隔离：pytest 全程使用独立 sqlite 库，不污染默认 runtime 数据。

验收方若通过环境变量指定 WORKBENCH_DB，则尊重该选择。
"""
from __future__ import annotations

import os
from pathlib import Path

_TEST_DB = Path(__file__).resolve().parents[1] / "runtime" / "pytest-workbench.sqlite3"

if not os.environ.get("WORKBENCH_DB"):
    os.environ["WORKBENCH_DB"] = str(_TEST_DB)
    if _TEST_DB.exists():
        _TEST_DB.unlink()
