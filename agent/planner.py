"""模型提议：根据用户原话提出要调用哪些工具。

模型可用时由模型提议（函数调用）；模型关闭、回放没命中、断网时改用规则提议。
两种提议都只是候选，下一步一律交给 adjudicator.py 由代码裁决。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from adapters.data_source import DataSource

from .contracts import ToolCall
from .llm import LLMClient, ModelUnavailable
from .prompts import PROPOSE_SYSTEM
from .tools import brand_of, normalize, tool_specs

MAX_CALLS = 6
RECORDS_INTENT = re.compile(r"投诉明细|逐条|每一条|每条投诉|投诉内容|投诉记录|具体投诉|都在投诉什么|投诉原文|投诉详情")
GRAPH_INTENT = re.compile(r"关联主体|关联公司|关联企业|老板名下|法人名下|股东|图谱|关联明细")
SELF_INTENT = re.compile(r"本店|我的店|我店|我们店|自己的店|我家店")


@dataclass
class Proposal:
    calls: list[ToolCall]
    source: str                      # model / rules
    text: str = ""                   # 模型没调用工具时的直接回复
    info: dict = field(default_factory=dict)
    fallback: str = ""               # 为什么改用规则（空 = 没有改用）


def find_store_ref(query: str, data: DataSource) -> str:
    """规则版的门店识别：先看书名号/引号里的名字，再在门店名录里找最长匹配。"""
    quoted = re.findall(r"[「“《『](.+?)[」”》』]", query or "")
    if quoted:
        return quoted[0].strip()
    q = normalize(query)
    names = sorted({s["store_name"] for s in data.stores()}, key=len, reverse=True)
    for name in names:
        if normalize(name) in q:
            return name
    brands = sorted({brand_of(s["store_name"]) for s in data.stores()}, key=len, reverse=True)
    for brand in brands:
        if len(brand) >= 2 and brand in q:
            return brand
    return ""


def rule_propose(query: str, data: DataSource, role: str) -> list[ToolCall]:
    ref = find_store_ref(query, data)
    if not ref and role == "merchant" and SELF_INTENT.search(query or ""):
        ref = "本店"
    if not ref:
        return []
    calls = [ToolCall("search_merchant", {"name": ref}, "r1", "rules")]
    if RECORDS_INTENT.search(query):
        calls.append(ToolCall("get_complaints", {"store": ref, "detail": "records"}, "r2", "rules"))
    if GRAPH_INTENT.search(query):
        calls.append(ToolCall("get_related_parties", {"store": ref, "detail": "graph"}, "r3", "rules"))
    return calls


def _parse_calls(raw_calls: list[dict]) -> list[ToolCall]:
    calls = []
    for item in raw_calls[:MAX_CALLS]:
        try:
            args = json.loads(item.get("arguments") or "{}")
            if not isinstance(args, dict):
                args = {"_raw": str(args)}
        except ValueError:
            args = {"_raw": str(item.get("arguments"))[:80]}
        calls.append(ToolCall(item["name"], args, item.get("id", ""), "model"))
    return calls


def propose(query: str, role: str, data: DataSource, llm: LLMClient | None) -> Proposal:
    fallback = ""
    if llm is not None and llm.enabled:
        try:
            result = llm.chat([{"role": "system", "content": PROPOSE_SYSTEM}, {"role": "user", "content": query}],
                              tools=tool_specs(), max_tokens=400)
            info = {"model": result.get("model"), "tokens": result.get("usage"), "ms": result.get("ms", 0),
                    "source": result.get("source"), "cassette": result.get("key"),
                    "raw_calls": result.get("tool_calls"), "raw_text": (result.get("content") or "")[:300]}
            return Proposal(_parse_calls(result.get("tool_calls") or []), "model", (result.get("content") or "").strip(), info)
        except ModelUnavailable as error:
            fallback = error.message
    elif llm is not None:
        fallback = "模型已关闭"
    return Proposal(rule_propose(query, data, role), "rules", "", {}, fallback)
