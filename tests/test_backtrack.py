"""证据回溯：团队权限 rights.generate＋储值关系约束、二次确认、审计；证据按层、带来源编号；暴雷标签和联系方式不外露。"""

import re

import pytest

from adapters.views import RIGHTS_QUERY, evidence_chain
from src import agent_stub, audit
from src.permissions import User
from ui.backtrack_view import backtrack_markdown, card_months


def last_audit():
    return audit.recent(1)[0]


@pytest.mark.parametrize("role,related,mid,ok,why", [
    ("consumer", ["M0134"], "M0134", True, ""),
    ("consumer", ["M0131"], "M0134", False, "关系约束不满足"),        # 没有储值关系：ABAC 拒绝
    ("analyst", [], "M0134", True, ""),
    ("admin", [], "M0026", True, ""),
    ("regulator", [], "M0134", False, "无权执行 rights.generate"),   # 团队权限表里监管人员没有这一项
    ("merchant", ["M0134"], "M0134", False, "无权执行 rights.generate"),
])
def test_permissions_follow_team_rules(role, related, mid, ok, why):
    result = evidence_chain(role, related, mid, confirmed=True)
    assert result.ok is ok and why in result.reason
    row = last_audit()
    assert row[3] == "rights_backtrack" and row[4] == ("ok" if ok else "refused")             # 拒绝也留痕
    assert row[5] == ("backtrack" if ok else "refused")


def test_sensitive_operation_needs_confirmation():
    result = evidence_chain("consumer", ["M0134"], "M0134", confirmed=False)
    assert not result.ok and "勾选" in result.reason
    assert result.layers == [] and result.report is None                              # 没确认就不取数


def test_layers_sources_and_consumer_sees_no_raw_records():
    result = evidence_chain("consumer", ["M0134"], "M0134", confirmed=True)
    assert [layer["layer"] for layer in result.layers] == ["主体层", "司法层", "门店层", "关联层"]
    items = [i for layer in result.layers for i in layer["items"]]
    assert [i["source_id"] for i in items] == ["B-M0134", "J-M0134-2", "ST-M0134", "S-2026-06", "C-M0134-4", "G-M0134"]
    assert all(i["ok"] and i["lines"] for i in items)
    assert all(i["records"] == [] for i in items) and any(i["record_ids"] for i in items)
    assert result.report.status == "注销" and result.report.score == 68
    analyst = evidence_chain("analyst", [], "M0134", confirmed=True)
    assert any(i["records"] for layer in analyst.layers for i in layer["items"])


def test_team_agent_gives_the_rights_advice():
    result = evidence_chain("consumer", ["M0134"], "M0134", confirmed=True)
    team = agent_stub.respond(RIGHTS_QUERY, User("U001", "consumer", {"M0134"}))
    assert team["status"] == "ok" and result.team_advice == team["answer"] and "12315" in result.team_advice


def test_demo_user_card_from_team_data():
    result = evidence_chain("consumer", ["M0131"] + ["M0026"], "M0026", confirmed=True)
    assert [c["card_id"] for c in result.cards] == ["PC-001-2485"]
    assert card_months(result.cards[0]) == 14 and result.report.status == "吊销"


def test_fault_marks_source_unavailable():
    result = evidence_chain("consumer", ["M0134"], "M0134", confirmed=True, fault="legal_check")
    judicial = next(i for layer in result.layers for i in layer["items"] if i["tool"] == "legal_check")
    assert not judicial["ok"] and judicial["lines"] == ["取不到（数据源不可用）"] and judicial["source_id"] == ""
    assert result.report.dimension("judicial_risk").availability == "none"


def test_markdown_checklist_is_safe_to_hand_out():
    for role, related in (("consumer", ["M0134"]), ("analyst", [])):
        text = backtrack_markdown(evidence_chain(role, related, "M0134", confirmed=True))
        assert "仿真数据" in text and "不构成法律、投资或征信意见" in text and "B-M0134" in text and "J-0134-1" in text
        assert "is_blowup" not in text and "blowup_date" not in text
        assert not re.search(r"https?://|www\.", text)
        assert not re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", text)                       # 没有手机号
        assert "职业闭店" not in text and "圈钱" not in text
