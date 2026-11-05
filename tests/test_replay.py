"""断网回放：五个演示用例的模型回复全部来自录制，结果与录制时一致。

改了提示词、证据格式或替身数据却没重录时，这里会失败——提醒运行：
    python scripts/record_demo.py --mode record
"""

import json
import socket
from pathlib import Path

import pytest

from adapters.data_source import load_standin
from agent.llm import LLMClient
from agent.pipeline import Agent
from demo.cases import DEMO_CASES
from standin.engine import StandinEngine

ROOT = Path(__file__).resolve().parent.parent
TRANSCRIPT = json.loads((ROOT / "demo" / "demo_transcript.json").read_text(encoding="utf-8"))


@pytest.fixture
def offline(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise OSError("测试断网：不允许联网")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    for name in ("PREMAP_MODEL_NAME", "PREMAP_MODEL_BASE_URL", "PREMAP_CASSETTE_DIR", "PREMAP_MODEL_API_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("case", DEMO_CASES, ids=[c.key for c in DEMO_CASES])
def test_demo_case_replays_offline(offline, case):
    agent = Agent(load_standin(), StandinEngine(), LLMClient(mode="replay"))
    turn = agent.run(case.query, case.role, case.own_store or None)
    if case.choose:
        turn = agent.choose(turn, case.choose)
    assert not turn.model_notes, f"回放没命中录制：{turn.model_notes}（请重新录制）"
    expected = next(t for t in TRANSCRIPT if t["group"] == f"演示用例·{case.title}")
    assert turn.reply == expected["reply"]
    assert turn.outcome == expected["outcome"]
    sources = [s.label for s in turn.trace if s.stage in ("propose", "generate")]
    if case.key != "inject":                           # 恶意提问在守卫就被拦下，模型一次都没调用
        assert any("回放录制" in label for label in sources)
    else:
        assert sources == []
