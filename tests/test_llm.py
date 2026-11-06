"""模型客户端：录制、断网回放、没命中时报“不可用”；认团队的环境变量写法；密钥不进录制文件。"""

import json
import os

import pytest

from agent import llm as llm_module
from agent.llm import LLMClient, ModelUnavailable

FAKE_RESPONSE = {"choices": [{"message": {"content": "光影美容（龙华店）总分 11 分，低危。"}}],
                 "model": "fake-model", "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
SECRET = "sk-test-secret-should-never-be-saved"
ENV_NAMES = ("PREMAP_MODEL_API_KEY", "PREMAP_MODEL_NAME", "PREMAP_MODEL_BASE_URL", "PREMAP_MODEL_MODE",
             "LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "MOCK_MODE")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def messages():
    return [{"role": "system", "content": "s"}, {"role": "user", "content": "报告摘要"}]


def test_record_then_replay_offline(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_API_KEY", SECRET)
    calls = []
    monkeypatch.setattr(LLMClient, "_post", lambda self, payload: calls.append(payload) or FAKE_RESPONSE)
    first = LLMClient(mode="record", cassette_dir=tmp_path).chat(messages())
    assert first["source"] == "live" and "11 分" in first["content"]
    saved = next(tmp_path.glob("*.json")).read_text(encoding="utf-8")
    assert SECRET not in saved and "Authorization" not in saved

    def offline(self, payload):
        raise AssertionError("回放模式不应联网")
    monkeypatch.setattr(LLMClient, "_post", offline)
    again = LLMClient(mode="replay", cassette_dir=tmp_path).chat(messages())
    assert again["source"] == "cassette" and again["content"] == first["content"]
    LLMClient(mode="record", cassette_dir=tmp_path).chat(messages())        # 录过的不重录
    assert len(calls) == 1


def test_replay_key_does_not_depend_on_model_name(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_API_KEY", SECRET)
    monkeypatch.setattr(LLMClient, "_post", lambda self, payload: FAKE_RESPONSE)
    monkeypatch.setenv("LLM_MODEL", "deepseek-flash")
    LLMClient(mode="record", cassette_dir=tmp_path).chat(messages())
    monkeypatch.setenv("LLM_MODEL", "deepseek-chat")                         # 队友照团队示例写模型名
    assert LLMClient(mode="replay", cassette_dir=tmp_path).chat(messages())["source"] == "cassette"


def test_replay_miss_and_off(tmp_path):
    with pytest.raises(ModelUnavailable) as miss:
        LLMClient(mode="replay", cassette_dir=tmp_path).chat(messages())
    assert miss.value.code == "cassette_miss"
    with pytest.raises(ModelUnavailable):
        LLMClient(mode="off", cassette_dir=tmp_path).chat(messages())


def test_live_without_key(tmp_path):
    client = LLMClient(mode="live", cassette_dir=tmp_path)
    assert not client.key_configured
    with pytest.raises(ModelUnavailable) as error:
        client.chat(messages())
    assert error.value.code == "no_key"


def test_team_env_names(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
    monkeypatch.setenv("LLM_MODEL", "deepseek-chat")
    monkeypatch.setenv("LLM_API_KEY", SECRET)
    client = LLMClient()
    assert client.base_url == "https://api.deepseek.com/v1" and client.model == "deepseek-chat" and client.key_configured
    assert client.mode == "replay"                                           # 默认回放
    monkeypatch.setenv("MOCK_MODE", "1")
    assert LLMClient().mode == "off"                                         # 团队约定：MOCK_MODE=1 不调用模型
    monkeypatch.setenv("PREMAP_MODEL_MODE", "replay")
    assert LLMClient().mode == "replay"                                      # 界面专用设置优先


def test_status_never_contains_key(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_API_KEY", SECRET)
    status = LLMClient(mode="live", cassette_dir=tmp_path).status()
    assert SECRET not in json.dumps(status, ensure_ascii=False) and status["key_configured"] is True


def test_dotenv_does_not_override(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_MODEL=from-file\nPREMAP_TEST_ONLY=1\n", encoding="utf-8")
    monkeypatch.setenv("LLM_MODEL", "from-env")
    monkeypatch.delenv("PREMAP_TEST_ONLY", raising=False)
    llm_module.load_dotenv(env_file)
    assert os.environ["LLM_MODEL"] == "from-env" and os.environ["PREMAP_TEST_ONLY"] == "1"
    monkeypatch.delenv("PREMAP_TEST_ONLY", raising=False)
