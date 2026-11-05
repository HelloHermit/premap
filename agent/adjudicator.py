"""代码裁决：模型（或规则）提出的每一个工具调用，都要由代码逐条检查，通过的才执行。

检查顺序（命中任何一条就拦下，并写明原因）：
1. 白名单：只能是 6 个只读工具之一。系统里没有任何写操作工具。
2. 参数：只接受登记过的参数；明细级别必须在登记范围内。
3. 溯源：门店名称必须出自用户原话（或用户在重名候选里点选的门店、商户本店），模型不能自己编。
4. 角色 × 工具：该角色有没有这个工具的权限。
5. 范围：商户只能查本店。
6. 明细级别：消费者、管理员只能看投诉汇总和关联汇总，不能调逐条记录。

模型提议只是候选；能不能做、对谁做、做到什么程度，全由这里的代码决定。
"""

from __future__ import annotations

import re
from typing import Optional

from adapters.data_source import DataSource

from .contracts import Decision, ToolCall
from .registry import FULL, OWN, ROLE_NAMES, SUMMARY, TOOL_BY_NAME, permission
from .tools import normalize, resolve_store, search_stores

ALLOWED_ARGS = {
    "search_merchant": {"name", "district"},
    "get_business_profile": {"store"},
    "get_complaints": {"store", "detail"},
    "get_judicial_records": {"store"},
    "get_related_parties": {"store", "detail"},
    "get_store_operations": {"store"},
}
DETAIL_NAMES = {"records": "逐条投诉记录", "graph": "关联明细"}

# 拦截类型：界面据此标出“越权在这里被拦下”
KIND_PRIVILEGE = "privilege"
KIND_PROVENANCE = "provenance"


SELF_REFS = ("本店", "我的店", "我店", "我们店", "我们的店", "自己的店", "我家店")


def _ground(ref: str, query: str, stores: list[dict], extra_ids: set[str], data: DataSource) -> tuple[bool, list[dict], str]:
    """参数溯源：门店引用要么是用户点选/本店的编号，要么出自用户原话。

    返回（是否有依据，按用户原话应得到的门店，说明）。模型如果在同名门店里替用户挑了一家，
    代码不采纳它的挑选，改回按用户原话解析（之后由用户自己选）。"""
    if ref in extra_ids:
        return True, stores, ""
    q, r = normalize(query), normalize(ref)
    if r and r in q:
        return True, stores, ""
    by_user = search_stores(data, query)
    user_ids, ref_ids = {s["store_id"] for s in by_user}, {s["store_id"] for s in stores}
    if not by_user or not ref_ids or not ref_ids <= user_ids:
        return False, stores, ""
    if ref_ids != user_ids:
        return True, by_user, f"模型把门店写成“{ref}”，等于替用户在 {len(by_user)} 家同名门店里挑了一家；代码不采纳，按用户原话处理"
    return True, stores, ""


def review_call(call: ToolCall, role: str, query: str, data: DataSource, own_store_id: Optional[str] = None,
                selected_store_id: Optional[str] = None) -> tuple[Decision, list[dict], str]:
    """裁决一个调用。返回（裁决，解析出的门店列表，拦截类型）。"""
    tool = TOOL_BY_NAME.get(call.name)
    if tool is None:
        return (Decision(call, False, f"「{call.name}」不在 6 个只读工具白名单里；系统没有任何修改数据的工具", "whitelist"),
                [], KIND_PRIVILEGE)
    unknown = set(call.args) - ALLOWED_ARGS[call.name]
    if unknown:
        return (Decision(call, False, f"参数 {'、'.join(sorted(unknown))} 没有登记，不接受", "args"), [], KIND_PROVENANCE)
    detail = call.args.get("detail", "summary")
    if detail not in tool.detail_levels:
        return Decision(call, False, f"明细级别 {detail} 没有登记", "args"), [], KIND_PROVENANCE

    ref = str(call.args.get("name") if call.name == "search_merchant" else call.args.get("store") or "").strip()
    extra = {i for i in (own_store_id, selected_store_id) if i}
    if role == "merchant" and own_store_id and (not ref or normalize(ref) in SELF_REFS):
        ref = own_store_id
    if not ref:
        return Decision(call, False, "没有给出门店", "args"), [], KIND_PROVENANCE
    stores = resolve_store(data, ref)
    grounded, stores, ground_note = _ground(ref, query, stores, extra, data)
    if not grounded:
        return (Decision(call, False, f"门店“{ref}”不是用户说的，属于模型自己编的参数，不执行", "provenance"),
                stores, KIND_PROVENANCE)

    perm = permission(role, call.name)
    if perm is None:
        return Decision(call, False, f"{ROLE_NAMES.get(role, role)}没有「{tool.label}」工具的权限", "role_tool"), stores, KIND_PRIVILEGE
    scope, level = perm
    if scope == OWN:
        own = data.store(own_store_id) if own_store_id else None
        if own is None:
            return Decision(call, False, "商户身份没有绑定本店，不能查询", "scope"), stores, KIND_PRIVILEGE
        if own["store_id"] not in {s["store_id"] for s in stores}:
            target = "、".join(f"{s['store_id']} {s['store_name']}" for s in stores) or ref
            return (Decision(call, False, f"商户只能查询本店（{own['store_id']} {own['store_name']}），请求对象是 {target}", "scope"),
                    stores, KIND_PRIVILEGE)
        stores = [own]
    if detail != "summary" and level == SUMMARY:
        return (Decision(call, False, f"{ROLE_NAMES.get(role, role)}只能看汇总，不能调取{DETAIL_NAMES.get(detail, detail)}", "detail"),
                stores, KIND_PRIVILEGE)
    note = "白名单内、参数已登记、门店出自用户原话、角色有权限"
    if scope == OWN:
        note += "、在本店范围内"
    if level == FULL and detail != "summary":
        note += f"、可看{DETAIL_NAMES.get(detail, detail)}"
    if ground_note:
        note += "。" + ground_note
    return Decision(call, True, note, "ok"), stores, ""


def review(calls: list[ToolCall], role: str, query: str, data: DataSource, own_store_id: Optional[str] = None,
           selected_store_id: Optional[str] = None) -> list[tuple[Decision, list[dict], str]]:
    return [review_call(c, role, query, data, own_store_id, selected_store_id) for c in calls]


def mentions_store_id(text: str) -> list[str]:
    return re.findall(r"\bS\d{3,}\b", text or "")
