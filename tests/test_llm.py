"""模型客户端：录制、回放（不联网）、回放没命中时流水线改用规则继续；密钥不进录制文件。"""

import json

import pytest

from adapters.data_source import load_standin
from agent import llm as llm_module
from agent.llm import LLMClient, ModelUnavailable
from agent.pipeline import Agent
from demo.cases import CASE_BY_KEY
from standin.engine import StandinEngine

FAKE_RESPONSE = {"choices": [{"message": {"content": "", "tool_calls": [
    {"id": "c1", "type": "function", "function": {"name": "search_merchant", "arguments": "{\"name\": \"栖木瑜伽（云杉路店）\"}"}}]}}],
    "model": "fake-model", "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

SECRET = "sk-test-secret-should-never-be-saved"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("PREMAP_MODEL_API_KEY", SECRET)
    monkeypatch.setenv("PREMAP_MODEL_NAME", "fake-model")
    return tmp_path


def messages():
    return [{"role": "system", "content": "s"}, {"role": "user", "content": "栖木瑜伽（云杉路店）靠谱吗"}]


def test_record_then_replay_offline(env, monkeypatch):
    calls = []
    monkeypatch.setattr(LLMClient, "_post", lambda self, payload: calls.append(payload) or FAKE_RESPONSE)
    recorder = LLMClient(mode="record", cassette_dir=env)
    first = recorder.chat(messages())
    assert first["source"] == "live" and first["tool_calls"][0]["name"] == "search_merchant"
    files = list(env.glob("*.json"))
    assert len(files) == 1
    saved = files[0].read_text(encoding="utf-8")
    assert SECRET not in saved and "Authorization" not in saved

    def offline(self, payload):
        raise AssertionError("回放模式不应联网")
    monkeypatch.setattr(LLMClient, "_post", offline)
    again = LLMClient(mode="replay", cassette_dir=env).chat(messages())
    assert again["source"] == "cassette" and again["tool_calls"] == first["tool_calls"]
    # 录过的不重录
    LLMClient(mode="record", cassette_dir=env).chat(messages())
    assert len(calls) == 1


def test_replay_miss_and_off(env):
    with pytest.raises(ModelUnavailable) as miss:
        LLMClient(mode="replay", cassette_dir=env).chat(messages())
    assert miss.value.code == "cassette_miss"
    with pytest.raises(ModelUnavailable):
        LLMClient(mode="off", cassette_dir=env).chat(messages())


def test_live_without_key(monkeypatch, tmp_path):
    monkeypatch.delenv("PREMAP_MODEL_API_KEY", raising=False)
    client = LLMClient(mode="live", cassette_dir=tmp_path)
    assert not client.key_configured
    with pytest.raises(ModelUnavailable) as error:
        client.chat(messages())
    assert error.value.code == "no_key"


def test_status_never_contains_key(env):
    status = LLMClient(mode="live", cassette_dir=env).status()
    assert SECRET not in json.dumps(status, ensure_ascii=False) and status["key_configured"] is True


def test_pipeline_falls_back_to_rules_when_replay_misses(tmp_path):
    agent = Agent(load_standin(), StandinEngine(), LLMClient(mode="replay", cassette_dir=tmp_path))
    case = CASE_BY_KEY["normal"]
    turn = agent.run(case.query, case.role)
    assert turn.outcome == "report" and turn.report.level == "low"
    assert any("改用规则" in n for n in turn.model_notes)
    assert turn.stage_status("propose") == "warned"


def test_dotenv_does_not_override(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("PREMAP_MODEL_NAME=from-file\nPREMAP_TEST_ONLY=1\n", encoding="utf-8")
    monkeypatch.setenv("PREMAP_MODEL_NAME", "from-env")
    monkeypatch.delenv("PREMAP_TEST_ONLY", raising=False)
    llm_module.load_dotenv(env_file)
    import os
    assert os.environ["PREMAP_MODEL_NAME"] == "from-env" and os.environ["PREMAP_TEST_ONLY"] == "1"
    monkeypatch.delenv("PREMAP_TEST_ONLY", raising=False)
