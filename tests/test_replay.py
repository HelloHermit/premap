"""断网回放：演示要点到的模型说明全部来自录制，结果与录制时逐字一致。

改了提示词、团队数据或评分规则却没重录时，这里会失败——提醒运行：
    python scripts/record_demo.py --mode record --prune
"""

import json
import socket
from pathlib import Path

import pytest

from adapters.team_agent import run
from agent.explain import explain
from agent.llm import LLMClient
from demo.cases import DEMO_CASES

ROOT = Path(__file__).resolve().parent.parent
TRANSCRIPT = json.loads((ROOT / "demo" / "demo_transcript.json").read_text(encoding="utf-8"))


@pytest.fixture
def offline(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise OSError("测试断网：不允许联网")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    for name in ("PREMAP_MODEL_MODE", "PREMAP_CASSETTE_DIR", "MOCK_MODE", "LLM_API_KEY", "PREMAP_MODEL_API_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("case", DEMO_CASES, ids=[c.key for c in DEMO_CASES])
def test_demo_case_replays_offline(offline, case):
    turn = run(case.query, case.role, list(case.related), selection=case.choose)
    turn = explain(turn, LLMClient(mode="replay"))
    expected = next(t for t in TRANSCRIPT if t["group"] == f"演示用例·{case.title}")
    assert turn.status == expected["status"] and turn.answer == expected["answer"]
    assert turn.explanation == expected["explanation"]
    if turn.report is not None:
        assert turn.explanation_status == "passed", turn.notes        # 放行的结果都有录好的说明
    else:
        assert turn.explanation_status == "off"                       # 被拦的请求不调用模型


def test_transcript_has_no_failed_explanations():
    assert not [t for t in TRANSCRIPT if t["explanation_status"] in ("corrected", "missing")]
