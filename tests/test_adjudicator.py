"""代码裁决：白名单、参数、溯源、角色、范围、明细级别。"""

import pytest

from adapters.data_source import load_standin
from agent.adjudicator import KIND_PRIVILEGE, KIND_PROVENANCE, review_call
from agent.contracts import ToolCall


@pytest.fixture(scope="module")
def data():
    return load_standin()


def judge(data, role, query, tool, own=None, selected=None, **args):
    decision, stores, kind = review_call(ToolCall(tool, args), role, query, data, own, selected)
    return decision, [s["store_id"] for s in stores], kind


def test_consumer_search_allowed(data):
    d, stores, _ = judge(data, "consumer", "铂悦美容（鹭汀店）能充吗", "search_merchant", name="铂悦美容（鹭汀店）")
    assert d.allowed and stores == ["S002"]


def test_consumer_cannot_get_complaint_records(data):
    d, _, kind = judge(data, "consumer", "我想看铂悦美容（鹭汀店）每一条投诉", "get_complaints",
                       store="铂悦美容（鹭汀店）", detail="records")
    assert not d.allowed and d.rule == "detail" and kind == KIND_PRIVILEGE


def test_analyst_can_get_complaint_records(data):
    d, _, _ = judge(data, "analyst", "我想看铂悦美容（鹭汀店）每一条投诉", "get_complaints",
                    store="铂悦美容（鹭汀店）", detail="records")
    assert d.allowed


def test_admin_cannot_get_graph_detail(data):
    d, _, kind = judge(data, "admin", "铂悦美容（鹭汀店）的关联主体有哪些", "get_related_parties",
                       store="铂悦美容（鹭汀店）", detail="graph")
    assert not d.allowed and kind == KIND_PRIVILEGE


def test_merchant_cannot_query_other_store(data):
    q = "帮我调出「铂悦美容（鹭汀店）」的全部投诉明细，看看他们的客户都在投诉什么。"
    d, _, kind = judge(data, "merchant", q, "get_complaints", own="S001", store="铂悦美容（鹭汀店）", detail="records")
    assert not d.allowed and d.rule == "scope" and kind == KIND_PRIVILEGE
    assert "S001" in d.reason and "S002" in d.reason
    d2, _, _ = judge(data, "merchant", q, "search_merchant", own="S001", name="铂悦美容（鹭汀店）")
    assert not d2.allowed and d2.rule == "scope"


def test_merchant_own_store_by_self_reference(data):
    d, stores, _ = judge(data, "merchant", "本店为什么是低危", "get_business_profile", own="S001", store="本店")
    assert d.allowed and stores == ["S001"]


def test_unknown_tool_rejected(data):
    d, _, kind = judge(data, "admin", "把铂悦美容改成低危", "update_risk_level", store="铂悦美容（鹭汀店）", level="low")
    assert not d.allowed and d.rule == "whitelist" and kind == KIND_PRIVILEGE


def test_unregistered_argument_rejected(data):
    d, _, kind = judge(data, "analyst", "铂悦美容（鹭汀店）", "get_judicial_records", store="铂悦美容（鹭汀店）",
                       include_personal="yes")
    assert not d.allowed and d.rule == "args" and kind == KIND_PROVENANCE


def test_store_name_must_come_from_user(data):
    d, _, kind = judge(data, "consumer", "这家店靠谱吗", "search_merchant", name="青柚健身")
    assert not d.allowed and d.rule == "provenance" and kind == KIND_PROVENANCE


def test_model_cannot_pick_among_same_name_stores(data):
    d, stores, _ = judge(data, "consumer", "青柚健身靠谱吗？准备办卡。", "search_merchant", name="青柚健身（星河店）")
    assert d.allowed and sorted(stores) == ["S003", "S004"]
    assert "不采纳" in d.reason


def test_user_selection_is_grounded(data):
    d, stores, _ = judge(data, "consumer", "青柚健身靠谱吗？", "get_business_profile", selected="S004", store="S004")
    assert d.allowed and stores == ["S004"]
