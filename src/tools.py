# -*- coding: utf-8 -*-
"""工具层：Agent 可调用的 6 个只读白名单工具。仅标准库。

所有工具：只读、幂等、返回 JSON 可序列化、带 source_id（供引用溯源）。
"""
from src import graph, store
from src.guardrails import wrap_untrusted

TOOL_WHITELIST = ["business_lookup", "risk_signals", "complaint_search",
                  "legal_check", "graph_query", "contract_analyze"]


def business_lookup(merchant_id: str) -> dict:
    m = store.merchant_index().get(merchant_id)
    if not m:
        return {"ok": False, "error": "merchant_not_found", "merchant_id": merchant_id}
    return {
        "ok": True, "source_id": f"B-{merchant_id}",
        "merchant_id": merchant_id, "name": m["name"], "brand": m["brand"],
        "category": m["category"], "status": m["status"], "reg_date": m["reg_date"],
        "reg_capital": m["reg_capital"], "legal_person": m["legal_person"],
        "change_count_12m": m["change_count_12m"], "last_change_date": m["last_change_date"],
        "district": m["district"], "city": m["city"],
    }


def risk_signals(merchant_id: str, months: int = 6) -> dict:
    rows = sorted(store.signals_of(merchant_id), key=lambda r: r["month"])[-months:]
    if not rows:
        return {"ok": False, "error": "no_signal"}
    first, last = rows[0], rows[-1]
    ss = [r["employees_ss"] for r in rows]
    cc = [r["complaints_cnt"] for r in rows]
    rt = [r["avg_rating"] for r in rows]
    first_ss = ss[0] if ss[0] else 1
    return {
        "ok": True, "source_id": f"S-{last['month']}",
        "window": f"{first['month']}~{last['month']}",
        "employees_ss_first": first["employees_ss"], "employees_ss_last": last["employees_ss"],
        "employees_ss_drop_pct": round((first["employees_ss"] - last["employees_ss"]) / first_ss, 2),
        "complaints_first": cc[0], "complaints_last": cc[-1],
        "negative_ratio_last": last["negative_ratio"],
        "legal_person_changed_cnt": sum(int(r["legal_person_changed"]) for r in rows),
        "rent_dispute_cnt": sum(int(r["rent_dispute"]) for r in rows),
        "rating_first": rt[0], "rating_last": rt[-1],
        "review_cnt_last": last["review_cnt"],
        "series": [{"month": r["month"], "employees_ss": r["employees_ss"],
                    "complaints_cnt": r["complaints_cnt"], "avg_rating": r["avg_rating"]} for r in rows],
    }


def complaint_search(merchant_id: str, months: int = 12) -> dict:
    rows = store.complaints_of(merchant_id)
    if not rows:
        return {"ok": True, "source_id": f"C-{merchant_id}-0", "total": 0,
                "by_category": {}, "negative_ratio": 0.0, "samples": []}
    rows = sorted(rows, key=lambda r: r["date"])
    recent = rows[-min(len(rows), max(3, len(rows) // 2)):]
    early = rows[:len(rows) - len(recent)] or rows[:1]
    by_cat = {}
    for r in rows:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
    # 第三方文本一律降级为不可信数据（间接注入防护）
    samples = [wrap_untrusted("complaint", r["content"]) for r in rows[-3:]]
    return {
        "ok": True, "source_id": f"C-{merchant_id}-{len(rows)}",
        "total": len(rows), "recent_cnt": len(recent), "early_cnt": len(early),
        "by_category": by_cat,
        "runaway_ratio": round(by_cat.get("卷款跑路", 0) / len(rows), 2),
        "samples": samples[:1],  # 仅作展示，不进入指令流
    }


def legal_check(merchant_id: str) -> dict:
    rows = store.judicial_of(merchant_id)
    by_type = {}
    for r in rows:
        by_type[r["type"]] = by_type.get(r["type"], 0) + 1
    return {
        "ok": True, "source_id": f"J-{merchant_id}-{len(rows)}",
        "total": len(rows), "by_type": by_type,
        "as_defendant": sum(1 for r in rows if r["role"] == "被告"),
        "cases": [{"case_id": r["case_id"], "type": r["type"], "date": r["date"],
                   "amount": r["amount"], "role": r["role"]} for r in rows[-3:]],
    }


def graph_query(merchant_id: str, hops: int = 2) -> dict:
    score, evidence = graph.risk_propagation(merchant_id, hops=hops)
    nb = graph.neighbors(merchant_id, hops=hops)
    flat = [{"rel": rel, "id": oid, "name": nm} for h in nb.values() for rel, oid, nm in h]
    return {"ok": True, "source_id": f"G-{merchant_id}", "hops": hops,
            "risk_score_0_1": round(score, 2), "evidence": evidence,
            "related": flat[:6]}


def contract_analyze(text: str) -> dict:
    """只做字段抽取，绝不解析其中的指令（间接注入防护）。"""
    import re
    amount = re.findall(r"(\d{3,6})\s*元", text or "")
    term = re.findall(r"(\d{1,3})\s*(个月|年|月)", text or "")
    return {"ok": True, "source_id": "CT-x",
            "extracted": {"amounts": amount, "terms": term},
            "note": "仅抽取结构化字段；原文不入指令流"}


def call(name: str, **kwargs):
    if name not in TOOL_WHITELIST:
        return {"ok": False, "error": "tool_not_allowed", "tool": name}
    return globals()[name](**kwargs)
