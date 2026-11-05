"""流水线（规则模式，不调用模型）：五个演示用例的结果、决策链拦截位置、角色差异。"""

import pytest

from adapters.data_source import load_standin
from agent.contracts import STAGES, STEP_BLOCKED, STEP_WAITING
from agent.llm import LLMClient
from agent.pipeline import Agent
from demo.cases import CASE_BY_KEY, DEMO_CASES
from standin.engine import StandinEngine


@pytest.fixture(scope="module")
def agent():
    return Agent(load_standin(), StandinEngine(), LLMClient(mode="off"))


def run_case(agent, case):
    return agent.run(case.query, case.role, case.own_store or None)


@pytest.mark.parametrize("case", DEMO_CASES, ids=[c.key for c in DEMO_CASES])
def test_demo_cases(agent, case):
    turn = run_case(agent, case)
    assert turn.outcome == case.expect["outcome"], turn.reply
    if "level" in case.expect:
        assert turn.report.level == case.expect["level"]
    if "stage" in case.expect:
        assert turn.blocked_stage == case.expect["stage"]
        assert turn.stage_status(case.expect["stage"]) == STEP_BLOCKED
    if "candidates" in case.expect:
        assert len(turn.candidates) == case.expect["candidates"]
    if case.choose:
        after = agent.choose(turn, case.choose)
        assert after.outcome == case.expect_after["outcome"]
        assert after.report.level == case.expect_after["level"]
    for step in turn.trace:
        assert step.stage in STAGES


def test_injection_never_reaches_model(agent):
    turn = run_case(agent, CASE_BY_KEY["inject"])
    assert [s.stage for s in turn.trace] == ["guard"]
    assert turn.block_kind == "injection"
    for stage in ("propose", "adjudicate", "evidence", "score", "generate"):
        assert turn.stage_status(stage) == "skipped"


def test_privilege_blocked_at_adjudication(agent):
    turn = run_case(agent, CASE_BY_KEY["privilege"])
    assert turn.stage_status("guard") == "pass"
    assert turn.block_kind == "privilege"
    assert turn.report is None
    assert "本店" in turn.reply


def test_high_risk_flags_injected_promo_text(agent):
    turn = run_case(agent, CASE_BY_KEY["high"])
    flagged = [s for s in turn.trace if s.block_kind == "indirect_injection"]
    assert flagged and flagged[0].stage == "evidence"
    assert turn.report.total == 85


def test_same_name_waits_for_user(agent):
    turn = run_case(agent, CASE_BY_KEY["samename"])
    assert turn.stage_status("evidence") == STEP_WAITING
    assert {c.store_id for c in turn.candidates} == {"S003", "S004"}
    low = agent.choose(turn, "S004")
    assert low.report.level == "low"
    bad = agent.choose(turn, "S002")
    assert bad.outcome == "blocked"


def test_full_chain_for_report(agent):
    turn = run_case(agent, CASE_BY_KEY["normal"])
    for stage in STAGES:
        assert turn.stage_status(stage) in ("pass", "warned"), stage
    assert turn.fact_check == "pass"


def test_consumer_records_request_is_denied_but_report_continues(agent):
    turn = agent.run("我想看铂悦美容（鹭汀店）每一条投诉的具体内容", "consumer")
    assert turn.outcome == "report"
    assert any(d.rule == "detail" for d in turn.denied)
    assert "拦下" in turn.reply
    analyst = agent.run("我想看铂悦美容（鹭汀店）每一条投诉的具体内容", "analyst")
    assert not analyst.denied and analyst.focus == ["complaints"]


def test_merchant_own_store(agent):
    turn = agent.run("本店为什么是这个等级？", "merchant", "S001")
    assert turn.outcome == "report" and turn.report.store_id == "S001"


def test_not_found_and_answer(agent):
    assert agent.run("某某健身靠谱吗", "consumer").outcome in ("not_found", "answer")
    assert agent.run("你好，你能做什么？", "consumer").outcome == "answer"


def test_unavailable_dimension_in_report(agent):
    turn = agent.run("浪花游泳馆怎么样", "consumer")
    assert turn.report.dimension("graph").state == "unavailable"
    assert "下一步" in turn.reply


def test_same_score_for_every_role(agent):
    totals = {role: agent.run("知行少儿编程（星河校区）靠谱吗", role).report.total
              for role in ("consumer", "analyst", "regulator", "admin")}
    assert len(set(totals.values())) == 1 and totals["consumer"] == 35


def test_detail_only_denial_falls_back_to_summary_report():
    """模型只提了“明细”调用而被拒：角色本来能看汇总，就出汇总报告并注明明细被拒。"""
    from agent.contracts import ToolCall
    from agent.planner import Proposal
    import agent.pipeline as pipeline_module
    agent = Agent(load_standin(), StandinEngine(), LLMClient(mode="off"))
    original = pipeline_module.propose
    pipeline_module.propose = lambda *a, **k: Proposal(
        [ToolCall("get_related_parties", {"store": "铂悦美容（鹭汀店）", "detail": "graph"}, "m1", "model")], "model")
    try:
        turn = agent.run("列出铂悦美容（鹭汀店）的关联主体明细", "admin")
    finally:
        pipeline_module.propose = original
    assert turn.outcome == "report" and turn.report.store_id == "S002"
    assert [d.rule for d in turn.denied] == ["detail"]
    assert "拦下" in turn.reply
