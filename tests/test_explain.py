"""可选的模型说明：只给放行的结果写说明；校验不过就不显示；被拦的请求不调用模型。"""

from adapters.team_agent import run
from agent import explain as explain_module
from agent.explain import build_view, check, explain
from agent.llm import LLMClient, ModelUnavailable
from demo.cases import CASE_BY_KEY


class FakeLLM(LLMClient):
    def __init__(self, text):
        super().__init__(mode="live")
        self.text, self.calls = text, 0

    def chat(self, messages, tools=None, temperature=0, max_tokens=600):
        self.calls += 1
        return {"content": self.text, "tool_calls": [], "model": "fake", "usage": {}, "ms": 0, "source": "live", "key": "k"}


def high_turn():
    return run(CASE_BY_KEY["high"].query, "consumer", ["M0134"])


def test_passing_explanation_is_shown():
    text = "力健餐饮（福田店）总分 68 分，高危。主要原因是投诉信号和司法风险异常。建议暂缓办卡，不要大额预付。"
    turn = explain(high_turn(), FakeLLM(text))
    assert turn.explanation_status == "passed" and turn.explanation == text
    assert any("模型说明" in s.label and s.status == "pass" for s in turn.trace)


def test_wrong_number_level_or_wording_is_hidden():
    for bad in ("这家店总分 99 分，高危。", "这家店总分 68 分，属于低风险，可以放心充值。", "这家店一定会跑路。"):
        turn = explain(high_turn(), FakeLLM(bad))
        assert turn.explanation_status == "corrected" and turn.explanation == "", bad
        assert turn.answer.startswith("【力健餐饮（福田店）】")          # 团队模板回答原样保留


def test_blocked_request_never_calls_model():
    llm = FakeLLM("任何内容")
    turn = explain(run(CASE_BY_KEY["inject"].query, "consumer", ["M0131"]), llm)
    assert llm.calls == 0 and turn.explanation_status == "off"


def test_model_unavailable_falls_back_to_team_answer(monkeypatch):
    class Down(LLMClient):
        def chat(self, *a, **k):
            raise ModelUnavailable("cassette_miss", "回放模式下没有这句话的录制")
    turn = explain(high_turn(), Down(mode="replay"))
    assert turn.explanation_status == "missing" and turn.answer and turn.notes


def test_check_uses_team_verify_numbers():
    turn = high_turn()
    view = build_view(turn.report, "consumer", turn.query, turn.answer)
    ok, problems = check("总分 68 分，金额 123456 元。", turn.report, view, turn.query)
    assert not ok and any("团队 verify_numbers" in p for p in problems)


def test_off_mode_skips_model():
    turn = explain(high_turn(), LLMClient(mode="off"))
    assert turn.explanation_status == "off"
    assert explain_module.STATE_NAMES["unavailable"] == "数据不可得"


def test_state_claims_must_match_report():
    from agent.explain import state_claim_problems
    report = high_turn().report                       # 五维都有数据；门店经营面正常，其余异常
    assert state_claim_problems("门店经营面维度数据不可得。", report)
    assert state_claim_problems("门店经营面异常。", report)
    assert state_claim_problems("提到数据缺失。", report)
    assert not state_claim_problems("投诉信号异常；门店经营面正常。", report)
    assert not state_claim_problems("各维度状态均非“数据不可得”。没有维度状态为“数据不可得”。", report)
    graph_missing = run(CASE_BY_KEY["normal"].query, "consumer", ["M0131"], fault="graph_query").report
    assert not state_claim_problems("图谱关联数据不可得，总分可能偏低。", graph_missing)
    assert state_claim_problems("数据完整。", graph_missing)



def test_partial_dimension_gets_one_extra_line_and_may_be_called_partial():
    from adapters.team_agent import run
    from agent.explain import build_view, state_claim_problems
    normal = run("帮我看看力健餐饮（福田店）的风险", "analyst", [])
    assert all("可得性" not in d for d in build_view(normal.report, "analyst", normal.query, normal.answer)["维度"])  # 录制照常回放
    t = run("帮我看看力健餐饮（福田店）的风险", "analyst", [], fault="risk_signals")
    view = build_view(t.report, "analyst", t.query, t.answer)
    assert [d["名称"] for d in view["维度"] if "可得性" in d] == ["经营稳定性", "门店经营面"]
    assert state_claim_problems("经营稳定性有部分数据取不到，只按工商信息计分。", t.report) == []
    assert state_claim_problems("经营稳定性数据不可得。", t.report)           # 没说“部分”就是说错了
    assert state_claim_problems("五个维度数据完整。", t.report)
