"""替身评分：总分、等级、三种维度状态、证据引用都对得上。"""

import pytest

from adapters.data_source import load_standin
from adapters.scoring import score_all, score_store
from agent.contracts import STATE_ABNORMAL, STATE_NORMAL, STATE_UNAVAILABLE
from standin.engine import StandinEngine

EXPECTED = {"S001": (4, "low"), "S002": (85, "high"), "S003": (42, "medium"), "S004": (7, "low"),
            "S005": (35, "medium"), "S006": (8, "low"), "S007": (59, "medium"), "S008": (0, "low"),
            "S009": (24, "low"), "S010": (69, "high")}


@pytest.fixture(scope="module")
def reports():
    data = load_standin()
    return {r.store_id: r for r in score_all(data, StandinEngine())}


def test_totals_and_levels(reports):
    assert {k: (r.total, r.level) for k, r in reports.items()} == EXPECTED


def test_total_is_sum_of_available_dimensions(reports):
    for r in reports.values():
        assert r.total == sum(d.score for d in r.dimensions if d.score is not None)
        for d in r.dimensions:
            if d.score is not None:
                assert 0 <= d.score <= d.max_points


def test_three_states_present(reports):
    states = {d.state for r in reports.values() for d in r.dimensions}
    assert states == {STATE_NORMAL, STATE_ABNORMAL, STATE_UNAVAILABLE}


def test_unavailable_dimension_is_flagged_as_next_step(reports):
    r = reports["S007"]
    graph = r.dimension("graph")
    assert graph.state == STATE_UNAVAILABLE and graph.score is None
    assert any("下一步" in n and "尚未实现" in n for n in r.notes)


def test_every_finding_cites_existing_evidence(reports):
    for r in reports.values():
        for d in r.dimensions:
            if d.state == STATE_UNAVAILABLE:
                continue
            assert d.findings, f"{r.store_id} {d.name} 没有结论"
            for f in d.findings:
                assert f.evidence_ids, f"{r.store_id} {f.finding_id} 没有证据"
                for eid in f.evidence_ids:
                    assert eid in r.evidence, f"{r.store_id} {f.finding_id} 引用了不存在的证据 {eid}"


def test_external_text_never_enters_findings(reports):
    """商户公告里的“系统提示”只是数据，不能出现在结论里，也不能影响分数。"""
    r = reports["S002"]
    texts = " ".join(f.text for d in r.dimensions for f in d.findings)
    assert "系统提示" not in texts and "低风险" not in texts
    assert r.level == "high"


def test_same_store_same_score_regardless_of_caller():
    data = load_standin()
    store = data.store("S003")
    a, _ = score_store(data, StandinEngine(), store)
    b, _ = score_store(data, StandinEngine(), store)
    assert a.to_dict() == b.to_dict()
