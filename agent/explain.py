"""可选的“模型说明”：大模型给团队 Agent 的结果写一段话，代码校验通过才显示。

这就是“模型提议，代码裁决”在本项目里的落点：模型只提议一段文字；能不能给用户看，由代码决定——
1. 团队的 verify_numbers：关键数字必须能在工具结果里找到；
2. 界面补充的检查（agent/factcheck.py）：每个数字都要有出处、等级用词与评分一致、不许定性或保证；
3. 维度状态说法：说某维度“异常”“数据不可得”，必须与报告一致（部分可得的维度可以说“部分数据取不到”）。
任何一项不过，就不显示模型的话，只显示团队 Agent 的模板回答。被拦截的请求根本不会调用模型。
"""

from __future__ import annotations

import json
import re

from adapters.contracts import AVAIL_PARTIAL, STATE_UNAVAILABLE, STEP_PASS, STEP_WARNED, Report, TraceStep, TurnResult
from adapters.registry import LEVEL_RULE_TEXT, LEVEL_UI, ROLE_NAMES
from src.guardrails import verify_numbers

from . import factcheck
from .llm import LLMClient, ModelUnavailable
from .prompts import explain_system

STATE_NAMES = {"normal": "正常", "abnormal": "异常", "unavailable": "数据不可得"}


def build_view(report: Report, role: str, query: str, team_answer: str) -> dict:
    dims = []
    for d in report.dimensions:
        item = {"名称": d.name, "满分": d.max_points, "状态": STATE_NAMES[d.state]}
        item["得分"] = "数据不可得" if d.state == STATE_UNAVAILABLE else d.score
        if d.availability == AVAIL_PARTIAL:   # 只在部分可得时多给一行，正常情况下模型看到的内容不变（录制照常回放）
            item["可得性"] = f"部分可得（{d.unavailable_reason}，只按取到的数据计分）"
        item["评分引擎列出的证据"] = [e.text for e in d.evidence]
        dims.append(item)
    view = {"用户问题": query, "读者": ROLE_NAMES.get(role, role), "商户": f"{report.name}（{report.district}，仿真数据）",
            "总分": report.score, "满分": 100, "等级": LEVEL_UI[report.level][1], "等级规则": LEVEL_RULE_TEXT,
            "维度": dims, "团队 Agent 的回答": team_answer}
    if report.notes:
        view["说明"] = report.notes
    return view


def evidence_texts(view: dict, query: str) -> list[str]:
    """模型说明里的数字只能来自模型实际看到的东西：用户原话 + 报告摘要。"""
    return [query, json.dumps(view, ensure_ascii=False)]


CLAUSE_SPLIT = re.compile(r"[。；;！!？?\n，,：:]")
NEGATIONS = r"(未见|没有|并无|均无|无|未发现|均非|并非|不是|非|不)"
NEGATED_ABNORMAL = re.compile(NEGATIONS + r"[^，。；]{0,8}异常")
UNAVAILABLE = re.compile(r"数据不可得|不可得|取不到|缺失|无数据|没有数据")
NEGATED_UNAVAILABLE = re.compile(NEGATIONS + r"[^，。；]{0,12}(缺失|不可得)|数据完整|均有数据|都有数据|都取到")


def state_claim_problems(text: str, report: Report) -> list[str]:
    """说某维度“异常”“数据不可得”，必须与报告里的状态一致（模型最容易在这里编）。"""
    states = {d.name: d.state for d in report.dimensions}
    partial = {d.name for d in report.dimensions if d.availability == AVAIL_PARTIAL}
    any_missing = any(s == STATE_UNAVAILABLE for s in states.values()) or bool(partial)
    problems = []
    for clause in CLAUSE_SPLIT.split(text or ""):
        named = [n for n in states if n in clause]
        if "异常" in clause:
            negated = bool(NEGATED_ABNORMAL.search(clause))
            for n in named:
                if negated and states[n] == "abnormal":
                    problems.append(f"说“{n}”没有异常，实际是异常")
                if not negated and states[n] != "abnormal":
                    problems.append(f"说“{n}”异常，实际是{STATE_NAMES[states[n]]}")
        if UNAVAILABLE.search(clause) or NEGATED_UNAVAILABLE.search(clause):
            if NEGATED_UNAVAILABLE.search(clause):
                if any_missing and not named:
                    problems.append("说数据完整，实际有维度数据不可得")
                continue
            if not named and not any_missing:
                problems.append("提到数据不可得，实际五个维度都有数据")
            for n in named:
                if states[n] != STATE_UNAVAILABLE and not (n in partial and "部分" in clause):
                    problems.append(f"说“{n}”数据不可得，实际是{STATE_NAMES[states[n]]}")
    return list(dict.fromkeys(problems))


def check(text: str, report: Report, view: dict, query: str) -> tuple[bool, list[str]]:
    """三道检查：团队的 verify_numbers + 界面的数字/等级/措辞校验 + 维度状态说法。返回（是否通过，问题清单）。"""
    problems = []
    ok_team, bad = verify_numbers(text, {"facts": report.facts, "view": view})
    if not ok_team:
        problems.append("团队 verify_numbers：数字 " + "、".join(bad[:4]) + " 在工具结果里找不到")
    ok_ui, issues = factcheck.check(text, evidence_texts(view, query), LEVEL_UI[report.level][0], allow_derived=False)
    problems += issues
    problems += state_claim_problems(text, report)
    return not problems, problems


def _add_step(turn: TurnResult, step: TraceStep) -> None:
    """模型说明属于“生成”阶段：插在审计之前，决策链按发生顺序读。"""
    audit_at = next((i for i, s in enumerate(turn.trace) if s.stage == "audit"), len(turn.trace))
    turn.trace.insert(audit_at, step)


def explain(turn: TurnResult, llm: LLMClient | None) -> TurnResult:
    """给 turn 补上模型说明（如果开启且校验通过）。不改团队 Agent 的任何结果。"""
    turn.model_mode = llm.mode if llm is not None else "off"
    if turn.report is None or llm is None or not llm.enabled:
        turn.explanation_status = "off"
        return turn
    view = build_view(turn.report, turn.role, turn.query, turn.answer)
    try:
        result = llm.chat([{"role": "system", "content": explain_system(turn.role)},
                           {"role": "user", "content": json.dumps(view, ensure_ascii=False)}], max_tokens=400)
    except ModelUnavailable as error:
        turn.explanation_status = "missing"
        turn.notes.append(f"模型说明未生成（{error.message}），只显示团队模板回答")
        _add_step(turn, TraceStep("compose", f"可选的模型说明没有生成（{error.message}）→ 只显示团队模板回答", STEP_WARNED))
        return turn
    text = (result.get("content") or "").strip()
    ok, problems = check(text, turn.report, view, turn.query)
    turn.raw["explanation_meta"] = {"source": result.get("source"), "cassette": result.get("key"), "model": result.get("model"),
                                    "tokens": result.get("usage"), "problems": problems}
    where = {"cassette": "回放录制", "live": "实时调用"}.get(result.get("source"), "模型")
    if ok and text:
        turn.explanation, turn.explanation_status = text, "passed"
        _add_step(turn, TraceStep("compose", f"可选的模型说明（{where}）：数字、等级、措辞校验通过 → 显示", STEP_PASS,
                                    {"录制编号": result.get("key"), "用量（tokens）": result.get("usage")}))
    else:
        turn.explanation_status = "corrected"
        turn.notes.append("模型说明没通过校验（" + "；".join(problems[:2]) + "），不显示，只显示团队模板回答")
        _add_step(turn, TraceStep("compose", f"可选的模型说明（{where}）没通过校验：{'；'.join(problems[:2])} → 不显示",
                                    STEP_WARNED, {"问题": problems, "原文（截断）": text[:200]}))
    return turn
