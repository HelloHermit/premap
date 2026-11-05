"""评分引擎插座。

默认使用 standin/engine.py 的替身评分（临时）。张萌的评分引擎到位后，设置环境变量
PREMAP_ENGINE=模块名:函数名 即可切换；对方函数的输入输出格式见 docs/需要队友配合.md。
界面永远只拿到 agent/contracts.py 里的 RiskReport。
"""

from __future__ import annotations

import importlib
import os

from adapters.data_source import DataSource
from agent.contracts import RiskReport, report_from_dict
from agent.tools import collect_for_scoring
from standin.engine import StandinEngine


class ExternalEngine:
    """正式评分引擎的接入口：对方函数接收 dict（门店 + 各工具结果），返回符合契约字段的 dict。"""

    def __init__(self, fn, spec: str):
        self.fn, self.name, self.rules = fn, f"评分引擎 {spec}", ()

    def score(self, store: dict, results: dict, evidence: dict) -> RiskReport:
        payload = {"store": store, "results": {name: {"data": r.data, "unavailable": r.unavailable, "reason": r.reason}
                                               for name, r in results.items()}}
        return report_from_dict(self.fn(payload), evidence, self.name)


def load_engine():
    spec = os.environ.get("PREMAP_ENGINE", "").strip()
    if not spec or spec == "standin":
        return StandinEngine()
    module_name, _, attr = spec.partition(":")
    return ExternalEngine(getattr(importlib.import_module(module_name), attr or "score"), spec)


def score_store(data: DataSource, engine, store: dict) -> tuple[RiskReport, dict]:
    """对一家店完成“取证 → 评分”，返回报告和各工具结果。"""
    results, evidence = collect_for_scoring(data, store)
    return engine.score(store, results, evidence), results


def score_all(data: DataSource, engine) -> list[RiskReport]:
    """辖区总览用：逐店评分（只用代码，不调用大模型）。"""
    return [score_store(data, engine, store)[0] for store in data.stores()]
