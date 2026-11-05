"""6 个只读工具。只读数据源，返回结构化结果和证据（来源表 + 记录编号）。

- 工具层就去掉个人信息字段（如投诉人编号），任何角色、包括模型都拿不到；
- 商户公告、投诉内容等外部文本标记为 external_text，交给模型前会包进 <external_data>，只当数据；
- “查到了但没有记录”和“数据不可得”分开表示：后者 unavailable=True。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Optional

from adapters.data_source import DataSource

from .contracts import Evidence
from .registry import PERSONAL_FIELDS, TOOL_BY_NAME, TOOLS

WINDOW_COMPLAINTS_DAYS = 90
WINDOW_YEAR_DAYS = 365
REFUND_CATEGORIES = ("退费难", "停业闭店")


@dataclass
class ToolResult:
    tool: str
    store_id: str
    data: dict[str, Any]
    evidence: list[Evidence] = field(default_factory=list)
    unavailable: bool = False
    reason: str = ""

    def external_texts(self) -> list[tuple[str, str]]:
        out = []
        for ev in self.evidence:
            if ev.external_text:
                for key in ("公告", "促销", "内容"):
                    text = ev.fields.get(key)
                    if text:
                        out.append((ev.evidence_id, str(text)))
        return out


# ---------------------------------------------------------------- 门店定位
def normalize(text: str) -> str:
    text = re.sub(r"\s+", "", text or "")
    return text.replace("(", "（").replace(")", "）").replace("「", "").replace("」", "").replace("“", "").replace("”", "")


def brand_of(store_name: str) -> str:
    return normalize(store_name).split("（")[0]


def _location_hint(store: dict, query: str) -> bool:
    """用户原话里是否提到了这家店的区名或路名（用来在重名门店里缩小范围）。"""
    district = store["district"]
    road = re.split(r"[0-9\s]", store["address"], maxsplit=1)[0]
    return any(token and token in query for token in (district, district.rstrip("区"), road))


def search_stores(data: DataSource, name: str, district: Optional[str] = None) -> list[dict]:
    """按名称检索门店，分五级：名称完全一致 > 品牌名一致 > 原话包含全名 > 原话包含品牌名 > 名称包含原话。
    只取最好的一级；同名门店全部返回，交给用户选，不替用户猜。"""
    query = normalize(name)
    if not query:
        return []
    tiers: dict[int, list[dict]] = {}
    for store in data.stores():
        full, brand = normalize(store["store_name"]), brand_of(store["store_name"])
        if query == full:
            tier = 0
        elif query == brand:
            tier = 1
        elif full in query:
            tier = 2
        elif len(brand) >= 2 and brand in query:
            tier = 3
        elif len(query) >= 2 and query in full:
            tier = 4
        else:
            continue
        tiers.setdefault(tier, []).append(store)
    if not tiers:
        return []
    best = tiers[min(tiers)]
    if district:
        best = [s for s in best if s["district"] == district or district.rstrip("区") in s["district"]] or best
    if len(best) > 1:
        hinted = [s for s in best if _location_hint(s, query)]
        if hinted:
            return hinted
    return best


def resolve_store(data: DataSource, ref: str) -> list[dict]:
    """把“门店名称或编号”解析成门店列表（0 个=没找到，1 个=确定，多个=重名）。"""
    ref = (ref or "").strip()
    if re.fullmatch(r"S\d{3,}", ref):
        store = data.store(ref)
        return [store] if store else []
    return search_stores(data, ref)


# ---------------------------------------------------------------- 小工具
def _d(value: str) -> date:
    return date.fromisoformat(value)


def _within(day: str, as_of: date, days: int) -> bool:
    return as_of - timedelta(days=days) <= _d(day) <= as_of


def months_between(start: date, end: date) -> int:
    months = (end.year - start.year) * 12 + (end.month - start.month)
    return months - (1 if end.day < start.day else 0)


def _num(text: str) -> Optional[float]:
    match = re.search(r"[0-9]+(?:\.[0-9]+)?", str(text or ""))
    return float(match.group(0)) if match else None


def _clean(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in PERSONAL_FIELDS and k != "complainant_ref"}


# ---------------------------------------------------------------- 6 个工具
def search_merchant(data: DataSource, name: str, district: Optional[str] = None) -> ToolResult:
    found = search_stores(data, name, district)
    candidates = []
    for store in found:
        merchant = data.merchant(store["merchant_id"]) or {}
        candidates.append({"store_id": store["store_id"], "store_name": store["store_name"], "district": store["district"],
                           "address": store["address"], "category": store["category"],
                           "merchant_masked": mask_company(merchant.get("merchant_name", "")),
                           "established": merchant.get("established_date", "")})
    ev = Evidence(f"Q-stores-{normalize(name)[:16]}", "search_merchant", "stores", [c["store_id"] for c in candidates],
                  f"门店检索“{name}”：命中 {len(candidates)} 家", {"命中门店": "、".join(c["store_id"] for c in candidates) or "无"})
    return ToolResult("search_merchant", "", {"query": name, "candidates": candidates}, [ev])


def get_business_profile(data: DataSource, store: dict) -> ToolResult:
    merchant = data.merchant(store["merchant_id"])
    if merchant is None:
        return ToolResult("get_business_profile", store["store_id"], {}, unavailable=True, reason="经营主体信息不可得")
    as_of = data.as_of
    established = _d(merchant["established_date"])
    changes = sorted(data.changes(merchant["merchant_id"]), key=lambda r: r["change_date"])
    rows = []
    evidence = [Evidence(f"BIZ-{merchant['merchant_id']}", "get_business_profile", "merchants", [merchant["merchant_id"]],
                         f"工商登记：{merchant['merchant_name']}，{merchant['established_date']} 成立，状态{merchant['status']}",
                         {"主体": merchant["merchant_name"], "法定代表人": merchant["legal_rep_masked"],
                          "注册资本（万元）": merchant["registered_capital_wan"], "成立日期": merchant["established_date"],
                          "经营状态": merchant["status"], "行业": merchant["industry"]})]
    for change in changes:
        recent = _within(change["change_date"], as_of, WINDOW_YEAR_DAYS)
        before, after = _num(change["before_value"]), _num(change["after_value"])
        decrease = change["change_type"] == "注册资本变更" and before is not None and after is not None and after < before
        rows.append({**change, "recent": recent, "capital_decrease": decrease})
        evidence.append(Evidence(change["change_id"], "get_business_profile", "business_changes", [change["change_id"]],
                                 f"{change['change_date']} {change['change_type']}：{change['before_value']} → {change['after_value']}",
                                 {"日期": change["change_date"], "类型": change["change_type"],
                                  "变更前": change["before_value"], "变更后": change["after_value"],
                                  "近 12 个月": "是" if recent else "否"}))
    return ToolResult("get_business_profile", store["store_id"], {
        "merchant": merchant, "age_months": months_between(established, as_of), "changes": rows}, evidence)


def get_complaints(data: DataSource, store: dict, detail: str = "summary") -> ToolResult:
    as_of = data.as_of
    rows = sorted((_clean(r) for r in data.complaints(store["store_id"])), key=lambda r: r["complaint_date"])
    recent = [r for r in rows if _within(r["complaint_date"], as_of, WINDOW_COMPLAINTS_DAYS)]
    by_category: dict[str, int] = {}
    for r in recent:
        by_category[r["category"]] = by_category.get(r["category"], 0) + 1
    refund = sum(by_category.get(c, 0) for c in REFUND_CATEGORIES)
    resolved = sum(1 for r in recent if r["status"] == "已解决")
    summary = {"total": len(rows), "recent": len(recent), "window_days": WINDOW_COMPLAINTS_DAYS,
               "by_category": by_category, "refund_or_closure": refund, "resolved": resolved,
               "amount_recent": sum(int(float(r["amount_yuan"] or 0)) for r in recent)}
    evidence = [Evidence(f"Q-complaints-{store['store_id']}", "get_complaints", "complaints",
                         [r["complaint_id"] for r in recent],
                         f"近 {WINDOW_COMPLAINTS_DAYS} 天投诉 {len(recent)} 条（全部 {len(rows)} 条），已解决 {resolved} 条",
                         {"近 90 天条数": len(recent), "其中退费难/停业闭店": refund, "已解决": resolved})]
    for r in recent:
        evidence.append(Evidence(r["complaint_id"], "get_complaints", "complaints", [r["complaint_id"]],
                                 f"{r['complaint_date']} {r['category']}（{r['status']}）",
                                 {"日期": r["complaint_date"], "渠道": r["channel"], "类型": r["category"],
                                  "金额（元）": r["amount_yuan"], "状态": r["status"], "内容": r["summary"]},
                                 external_text=True))
    data_out = {"summary": summary, "detail": detail}
    if detail == "records":
        data_out["records"] = recent
    return ToolResult("get_complaints", store["store_id"], data_out, evidence)


def get_judicial_records(data: DataSource, store: dict) -> ToolResult:
    as_of = data.as_of
    cases = sorted(data.judicial(store["merchant_id"]), key=lambda r: r["filing_date"])
    evidence = [Evidence(f"Q-judicial-{store['merchant_id']}", "get_judicial_records", "judicial", [c["case_id"] for c in cases],
                         f"司法记录 {len(cases)} 条", {"条数": len(cases)})]
    rows = []
    for case in cases:
        recent = _within(case["filing_date"], as_of, WINDOW_YEAR_DAYS)
        rows.append({**case, "recent": recent})
        evidence.append(Evidence(case["case_id"], "get_judicial_records", "judicial", [case["case_id"]],
                                 f"{case['filing_date']} {case['case_type']}（{case['party_role']}，{case['status']}）",
                                 {"立案日期": case["filing_date"], "类型": case["case_type"], "身份": case["party_role"],
                                  "金额（元）": case["amount_yuan"], "状态": case["status"],
                                  "近 12 个月": "是" if recent else "否"}))
    return ToolResult("get_judicial_records", store["store_id"], {"cases": rows}, evidence)


def get_related_parties(data: DataSource, store: dict, detail: str = "summary") -> ToolResult:
    relations = data.relations(store["merchant_id"])
    if relations is None:
        return ToolResult("get_related_parties", store["store_id"], {}, unavailable=True,
                          reason="关联关系数据源未覆盖该主体（数据不可得）")
    bad = [r for r in relations if r["related_status"] in ("注销", "吊销")]
    dishonest = [r for r in relations if str(r["related_dishonest"]) == "1"]
    summary = {"total": len(relations), "closed": len(bad), "dishonest": len(dishonest),
               "by_type": {t: sum(1 for r in relations if r["relation_type"] == t) for t in {r["relation_type"] for r in relations}}}
    evidence = [Evidence(f"Q-relations-{store['merchant_id']}", "get_related_parties", "relations",
                         [r["relation_id"] for r in relations],
                         f"关联主体 {len(relations)} 个，其中注销或吊销 {len(bad)} 个、失信 {len(dishonest)} 个",
                         {"关联主体数": len(relations), "注销或吊销": len(bad), "失信": len(dishonest)})]
    for r in relations:
        evidence.append(Evidence(r["relation_id"], "get_related_parties", "relations", [r["relation_id"], r["related_id"]],
                                 f"{r['relation_type']}：{r['related_name']}（{r['related_status']}）",
                                 {"关系": r["relation_type"], "关联主体": r["related_name"], "状态": r["related_status"],
                                  "失信": "是" if str(r["related_dishonest"]) == "1" else "否"}))
    data_out = {"summary": summary, "detail": detail}
    if detail == "graph":
        data_out["relations"] = relations
    return ToolResult("get_related_parties", store["store_id"], data_out, evidence)


def get_store_operations(data: DataSource, store: dict) -> ToolResult:
    rows = data.store_ops(store["store_id"])
    if rows is None:
        return ToolResult("get_store_operations", store["store_id"], {}, unavailable=True,
                          reason="门店经营数据源未覆盖该门店（数据不可得）")
    evidence = []
    for r in rows:
        fields = {"月份": r["month"], "评分": r["rating"], "评价数": r["review_count"],
                  "充值赠送比例": f"{round(float(r['prepaid_bonus_ratio']) * 100)}%", "促销": r["promo_text"]}
        if r["closure_notice"]:
            fields["公告"] = r["closure_notice"]
        evidence.append(Evidence(f"OPS-{store['store_id']}-{r['month']}", "get_store_operations", "store_ops",
                                 [f"{store['store_id']}@{r['month']}"],
                                 f"{r['month']} 评分 {r['rating']}，充值赠送比例 {fields['充值赠送比例']}"
                                 + (f"，公告：{r['closure_notice']}" if r["closure_notice"] else ""),
                                 fields, external_text=True))
    first, last = rows[0], rows[-1]
    data_out = {"months": [r["month"] for r in rows], "rating_first": float(first["rating"]), "rating_last": float(last["rating"]),
                "bonus_ratio_last": float(last["prepaid_bonus_ratio"]),
                "notices": [r["closure_notice"] for r in rows if r["closure_notice"]], "rows": rows}
    return ToolResult("get_store_operations", store["store_id"], data_out, evidence)


def mask_company(name: str) -> str:
    """候选列表里的主体名中间隐去两字，首尾保留到足以区分重名门店。"""
    if len(name) <= 6:
        return name
    keep_tail = 6 if len(name) >= 12 else 4
    return name[:4] + "**" + name[-keep_tail:]


# ---------------------------------------------------------------- 调度与给模型看的工具说明
DIMENSION_TOOLS = ("get_business_profile", "get_complaints", "get_judicial_records", "get_related_parties", "get_store_operations")


def run_tool(data: DataSource, name: str, store: Optional[dict] = None, **args: Any) -> ToolResult:
    if name not in TOOL_BY_NAME:
        raise KeyError(f"没有名为 {name} 的工具")
    if name == "search_merchant":
        return search_merchant(data, args.get("name", ""), args.get("district"))
    if store is None:
        raise ValueError("需要先确定门店")
    if name == "get_business_profile":
        return get_business_profile(data, store)
    if name == "get_complaints":
        return get_complaints(data, store, args.get("detail", "summary"))
    if name == "get_judicial_records":
        return get_judicial_records(data, store)
    if name == "get_related_parties":
        return get_related_parties(data, store, args.get("detail", "summary"))
    return get_store_operations(data, store)


def tool_specs() -> list[dict]:
    """OpenAI 兼容的函数说明（只有这 6 个只读工具）。"""
    specs = []
    for tool in TOOLS:
        if tool.name == "search_merchant":
            props = {"name": {"type": "string", "description": "用户说的门店名称，原样填写"},
                     "district": {"type": "string", "description": "用户提到的区域（可选）"}}
            required = ["name"]
        else:
            props = {"store": {"type": "string", "description": "门店名称（照用户原话）或门店编号"}}
            if len(tool.detail_levels) > 1:
                props["detail"] = {"type": "string", "enum": list(tool.detail_levels), "description": "明细级别"}
            required = ["store"]
        specs.append({"type": "function", "function": {
            "name": tool.name, "description": f"[只读] {tool.label}：{tool.description}",
            "parameters": {"type": "object", "properties": props, "required": required, "additionalProperties": False}}})
    return specs


def collect_for_scoring(data: DataSource, store: dict) -> tuple[dict[str, ToolResult], dict[str, Evidence]]:
    """评分规程：代码按固定顺序调用 5 个维度工具（明细级别取全），保证同一家店谁来查分数都一样。
    角色只决定之后能看到多少证据，不影响取证和计分。"""
    results = {
        "get_business_profile": get_business_profile(data, store),
        "get_complaints": get_complaints(data, store, "records"),
        "get_judicial_records": get_judicial_records(data, store),
        "get_related_parties": get_related_parties(data, store, "graph"),
        "get_store_operations": get_store_operations(data, store),
    }
    evidence: dict[str, Evidence] = {}
    for result in results.values():
        for ev in result.evidence:
            evidence[ev.evidence_id] = ev
    return results, evidence
