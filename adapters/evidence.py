"""证据来源：把评分引擎证据句子里的来源编号（如 [C-M0001-12]）对回取证工具、来源表和原始记录。

团队工具给每份结果都打了 source_id（B-商户、S-月份、C-投诉、J-司法、G-图谱、ST-门店），
评分引擎写证据时把它放在方括号里。这里只读团队的 src/store.py，不改任何数据。
"""

from __future__ import annotations

import re

from src import store

from .contracts import EvidenceItem
from .registry import STORE_LEASE, TOOL_INFO

SOURCE_RE = re.compile(r"\[((?:ST|[BSCJG])-[^\]]+)\]")
PREFIX_TOOL = {"B": "business_lookup", "S": "risk_signals", "C": "complaint_search", "J": "legal_check",
               "G": "graph_query", "ST": "store_lease"}
# 没写来源编号的证据（如“其中失信/限高 2 条”），按维度归到主要来源
DIM_DEFAULT_TOOL = {"business_stability": "business_lookup", "complaint_signal": "complaint_search",
                    "judicial_risk": "legal_check", "graph_risk": "graph_query", "store_health": "store_lease"}
HIDDEN_FIELDS = {"is_blowup", "blowup_date"}   # 暴雷标签是数据集的“答案”，界面不展示


def table_of(tool: str) -> str:
    return STORE_LEASE[2] if tool == "store_lease" else TOOL_INFO.get(tool, ("", "", ""))[2]


def tool_label(tool: str) -> str:
    return STORE_LEASE[0] if tool == "store_lease" else TOOL_INFO.get(tool, (tool, "", ""))[0]


def _signals_rows(mid: str, months: int = 6) -> list[dict]:
    rows = sorted(store.signals_of(mid), key=lambda r: r["month"])[-months:]
    return [{"月份": r["month"], "社保人数": r["employees_ss"], "投诉数": r["complaints_cnt"], "差评率": r["negative_ratio"],
             "法人变更": r["legal_person_changed"], "租赁纠纷": r["rent_dispute"], "评分": r["avg_rating"],
             "评价数": r["review_cnt"]} for r in rows]


def _graph_rows(mid: str, text: str) -> tuple[list[str], list[dict]]:
    """证据句子形如“同品牌关联方 X(M0140) 已暴雷 [G-hop1]”：找出这条关系边和关联方状态。"""
    others = re.findall(r"\((M\d{4})\)", text)
    index = store.merchant_index()
    edges = [r for r in store.relations() if {r["src_id"], r["dst_id"]} & {mid} and {r["src_id"], r["dst_id"]} & set(others)]
    ids, rows = [], []
    for other in others:
        direct = [e for e in edges if other in (e["src_id"], e["dst_id"])]
        m = index.get(other, {})
        ids.append(other)
        rows.append({"关联方": f"{m.get('name', '')}（{other}）", "关系": "、".join(sorted({e["rel"] for e in direct})) or "两跳关联",
                     "关联方状态": m.get("status", ""), "所在区": m.get("district", "")})
    return ids, rows


def records_for(tool: str, mid: str, facts: dict, text: str = "") -> tuple[list[str], list[dict]]:
    """返回（记录编号，原始记录）。只读。"""
    if tool == "business_lookup":
        b = facts.get("business") or {}
        if not b.get("ok"):
            return [], []
        row = {"商户编号": b["merchant_id"], "名称": b["name"], "状态": b["status"], "成立日期": b["reg_date"],
               "注册资本（万元）": b["reg_capital"], "法定代表人": b["legal_person"], "近 12 个月变更": b["change_count_12m"],
               "最近变更日期": b["last_change_date"], "所在区": b["district"]}
        return [b["merchant_id"]], [row]
    if tool == "risk_signals":
        rows = _signals_rows(mid)
        return [r["月份"] for r in rows], rows
    if tool == "complaint_search":
        rows = sorted(store.complaints_of(mid), key=lambda r: r["date"])
        return [r["complaint_id"] for r in rows], [
            {"投诉编号": r["complaint_id"], "日期": r["date"], "渠道": r["channel"], "分类": r["category"],
             "金额（元）": r["amount"], "内容（第三方文本，只作数据）": r["content"]} for r in rows]
    if tool == "legal_check":
        rows = sorted(store.judicial_of(mid), key=lambda r: r["date"])
        return [r["case_id"] for r in rows], [
            {"案号": r["case_id"], "类型": r["type"], "日期": r["date"], "金额（元）": r["amount"], "身份": r["role"],
             "法院": r["court"]} for r in rows]
    if tool == "graph_query":
        return _graph_rows(mid, text)
    if tool == "store_lease":
        rows = store.stores_of(mid)
        return [r["store_id"] for r in rows], [
            {"门店编号": r["store_id"], "门店名称": r["store_name"], "租约起": r["lease_start"], "租约止": r["lease_end"],
             "所在区": r["district"]} for r in rows]
    return [], []


def evidence_items(dim_key: str, lines: list[str], mid: str, facts: dict) -> list[EvidenceItem]:
    items = []
    last_tool = DIM_DEFAULT_TOOL[dim_key]
    for line in lines:
        sources = SOURCE_RE.findall(line)
        source_id = sources[0] if sources else ""
        tool = PREFIX_TOOL.get(source_id.split("-")[0], last_tool) if source_id else last_tool
        record_ids, records = records_for(tool, mid, facts, line)
        items.append(EvidenceItem(line, source_id or f"（同上：{tool_label(tool)}）", tool, table_of(tool), record_ids, records))
        last_tool = tool
    return items
