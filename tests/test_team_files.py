"""界面这边不改团队文件：评分引擎和后端（src/）、仿真数据与生成脚本（data/）、红队用例与评测脚本（redteam/）。

失败时：如果是队友正常更新了文件，运行 python scripts/check_team_files.py --update 刷新指纹；
如果是界面这边误改了，请撤销改动。
"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_team_files", ROOT / "scripts" / "check_team_files.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test_team_files_match_registered_fingerprints():
    assert check.differences() == []


def test_fingerprints_cover_engine_data_and_redteam():
    names = set(check.registered())
    for required in ("src/risk_engine.py", "src/agent_stub.py", "src/tools.py", "src/permissions.py", "src/guardrails.py",
                     "data/generators/gen_mock_data.py", "data/raw/merchants.csv", "redteam/cases.jsonl", "redteam/run_eval.py"):
        assert required in names
    assert sum(1 for n in names if n.startswith("data/raw/")) == 7
