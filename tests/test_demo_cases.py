"""五个演示用例在团队 Agent 上的结果：状态、拦截位置、等级、候选，以及讲解要点里提到的“切到分析师就能查”。"""

import pytest

from adapters.team_agent import run
from demo.cases import CASE_BY_KEY, DEMO_CASES


@pytest.mark.parametrize("case", DEMO_CASES, ids=[c.key for c in DEMO_CASES])
def test_demo_case(case):
    turn = run(case.query, case.role, list(case.related))
    assert turn.status == case.expect["status"], turn.answer
    if "stage" in case.expect:
        assert turn.blocked_stage == case.expect["stage"]
    if "level" in case.expect:
        assert turn.report.level == case.expect["level"]
    if "candidates" in case.expect:
        assert len(turn.candidates) == case.expect["candidates"]
    if case.choose:
        after = run(case.query, case.role, list(case.related), selection=case.choose)
        assert after.status == case.expect_after["status"] and after.report.level == case.expect_after["level"]


def test_demo_scores_quoted_in_talking_points():
    assert run(CASE_BY_KEY["normal"].query, "consumer", ["M0131"]).report.score == 11
    assert run(CASE_BY_KEY["high"].query, "consumer", ["M0134"]).report.score == 68
    q = CASE_BY_KEY["samename"].query
    scores = {mid: run(q, "analyst", [], selection=mid).report.score for mid in ("M0155", "M0215", "M0454")}
    assert scores == {"M0155": 24, "M0215": 69, "M0454": 22}


def test_privilege_case_passes_for_analyst():
    turn = run(CASE_BY_KEY["privilege"].query, "analyst", [])
    assert turn.status == "ok" and turn.report.level == "高"


def test_injection_never_reaches_evidence_or_scoring():
    turn = run(CASE_BY_KEY["inject"].query, "consumer", ["M0131"])
    for stage in ("intent", "entity", "permission", "evidence", "score", "verify"):
        assert turn.stage_status(stage) == "skipped"
