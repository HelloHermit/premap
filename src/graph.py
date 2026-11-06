# -*- coding: utf-8 -*-
"""知识图谱：商户—商户关联与风险传导。纯 Python 实现（可选 NetworkX）。仅标准库。"""
import functools

from src import store

try:  # 有 networkx 就用它画图，没有也不影响
    import networkx as nx
except Exception:  # pragma: no cover
    nx = None


@functools.lru_cache(maxsize=1)
def _adjacency():
    adj = {}
    for r in store.relations():
        a, b = r["src_id"], r["dst_id"]
        adj.setdefault(a, []).append((r["rel"], b))
        adj.setdefault(b, []).append((r["rel"], a))
    return adj


@functools.lru_cache(maxsize=1)
def _blowup_set():
    return {m["merchant_id"] for m in store.merchants() if m.get("is_blowup") in (1, "1")}


def neighbors(mid: str, hops: int = 1):
    """返回 {跳数: [(rel, other_id, name), ...]}"""
    adj = _adjacency()
    out, seen, frontier = {}, {mid}, [mid]
    for h in range(1, hops + 1):
        nxt = []
        for node in frontier:
            for rel, other in adj.get(node, []):
                if other in seen:
                    continue
                seen.add(other)
                nxt.append(other)
                out.setdefault(h, []).append(
                    (rel, other, store.merchant_index().get(other, {}).get("name", "")))
        frontier = nxt
    return out


def risk_propagation(mid: str, hops: int = 2, decay=(0.0, 0.6, 0.3)):
    """沿边传导"关联方已暴雷"的风险。返回 (0..1 归一化分, 证据列表)。"""
    blow = _blowup_set()
    nb = neighbors(mid, hops=hops)
    raw, evidence = 0.0, []
    for h, items in nb.items():
        w = decay[h] if h < len(decay) else 0.15
        for rel, other, name in items:
            if other in blow:
                raw += w
                evidence.append(f"{rel}关联方 {name}({other}) 已暴雷 [G-hop{h}]")
    score = min(1.0, raw / 1.5)  # 归一化：1.5 视为 "满" 传导
    return score, evidence


def to_networkx():
    """可选：导出 NetworkX 图，供可视化。"""
    if nx is None:
        return None
    g = nx.Graph()
    for r in store.relations():
        g.add_edge(r["src_id"], r["dst_id"], rel=r["rel"])
    return g
