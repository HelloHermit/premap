import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_audit_db(tmp_path, monkeypatch):
    """测试期间团队审计模块写到临时库，不碰本机的 data/premap.db。"""
    from src import audit
    monkeypatch.setattr(audit, "DB_PATH", str(tmp_path / "audit.db"))
