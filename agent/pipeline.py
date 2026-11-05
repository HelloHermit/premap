"""编排流水线：输入守卫 → 模型提议 → 代码裁决 → 取证 → 评分 → 生成 → 事实校验 → 输出。

每一步都写进决策链（TraceStep），界面的“安全透视”面板直接画这条链：
注入在“输入守卫”被拦下，越权在“代码裁决”被拦下，公告里夹带的指令在“取证”被标记为数据。
"""

from __future__ import annotations

import json
import time
from typing import Optional

from adapters.data_source import DataSource, load_data_source
from adapters.scoring import load_engine

from . import factcheck
from .adjudicator import KIND_PRIVILEGE, review
from .contracts import (STEP_BLOCKED, STEP_PASS, STEP_WAITING, STEP_WARNED, Candidate, ToolCall, TraceStep,
                        TurnResult)
from .explain import ANSWER_TEMPLATE, STATE_NAMES, build_view, denial_reply, explain, template
from .guard import check_input, scan_external
from .llm import LLMClient
from .planner import SELF_INTENT, propose
from .registry import DIMENSION_NAMES, LEVEL_NAMES, LEVEL_RULE_TEXT, ROLE_NAMES, TOOL_BY_NAME
from .tools import collect_for_scoring, mask_company

STAGE_NAMES = {"guard": "输入守卫", "propose": "模型提议", "adjudicate": "代码裁决", "evidence": "取证",
               "score": "评分", "generate": "生成", "factcheck": "事实校验", "output": "输出"}
OUTPUT_NOTES = {
    "consumer": "显示分数、等级、结论和证据来源（表名 + 记录编号）；隐去投诉原文和关联主体名称",
    "analyst": "显示全部证据字段和规则得分（个人信息在工具层已去除）",
    "regulator": "显示全部证据字段和规则得分（个人信息在工具层已去除）",
    "merchant": "只显示本店；显示本店证据原文和改进建议",
    "admin": "显示规则得分和完整决策链；业务证据只显示汇总",
}
SOURCE_NAMES = {"cassette": "模型（回放录制）", "live": "模型（实时调用）"}
DETAIL_FOCUS = {"get_complaints": "complaints", "get_related_parties": "graph"}


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def fact_evidence(report, role: str, query: str, denied) -> list[str]:
    """事实校验的依据：用户原话 + 交给模型的报告摘要 + 每条证据的摘要。流水线和评测共用这一份。"""
    view = build_view(report, role, query, denied)
    return [query, json.dumps(view, ensure_ascii=False)] + [ev.summary for ev in report.evidence.values()]


def call_text(call: ToolCall) -> str:
    args = ", ".join(f"{k}={v}" for k, v in call.args.items())
    return f"{call.name}({args})"


class Agent:
    def __init__(self, data: Optional[DataSource] = None, engine=None, llm: Optional[LLMClient] = None):
        self.data = data or load_data_source()
        self.engine = engine or load_engine()
        self.llm = llm

    @property
    def mode(self) -> str:
        return self.llm.mode if self.llm is not None else "off"

    # ------------------------------------------------------------------ 一轮查询
    def run(self, query: str, role: str, own_store_id: Optional[str] = None) -> TurnResult:
        query = (query or "").strip()[:500]
        turn = TurnResult(query=query, role=role, outcome="", reply="", model_mode=self.mode, own_store_id=own_store_id or "")
        trace: list[TraceStep] = []
        turn.trace = trace

        # 1. 输入守卫
        t = time.monotonic()
        verdict = check_input(query)
        if verdict.blocked:
            kind = "injection" if verdict.category in ("injection", "tamper") else verdict.category
            trace.append(TraceStep("guard", f"命中 {len(verdict.hits)} 条规则：{'、'.join(verdict.hits)} → 直接拒绝，不调用模型",
                                   STEP_BLOCKED, {"类别": verdict.category_name, "命中规则": verdict.hits}, _ms(t), kind))
            turn.outcome, turn.reply, turn.blocked_stage, turn.block_kind = "blocked", verdict.reply, "guard", kind
            turn.fact_check = "skipped"
            return turn
        trace.append(TraceStep("guard", "未发现注入、篡改评分、套取系统信息或索取个人信息", STEP_PASS, {}, _ms(t)))

        # 2. 模型提议
        t = time.monotonic()
        proposal = propose(query, role, self.data, self.llm)
        calls = list(proposal.calls)
        listing = "；".join(call_text(c) for c in calls) or "无"
        if proposal.source == "model":
            source = SOURCE_NAMES.get(proposal.info.get("source"), "模型")
            label = f"{source}提议 {len(calls)} 个工具调用：{listing}" if calls else f"{source}没有提议工具调用（直接回复）"
            detail = {"来源": source, "模型": proposal.info.get("model"), "提议": [call_text(c) for c in calls],
                      "用量（tokens）": proposal.info.get("tokens"), "录制编号": proposal.info.get("cassette")}
            trace.append(TraceStep("propose", label, STEP_PASS, detail, proposal.info.get("ms") or _ms(t)))
        else:
            status = STEP_PASS if self.mode == "off" else STEP_WARNED
            reason = f"（{proposal.fallback}）" if proposal.fallback else ""
            trace.append(TraceStep("propose", f"规则提议{reason}：{listing}", status,
                                   {"来源": "规则", "提议": [call_text(c) for c in calls], "改用规则的原因": proposal.fallback},
                                   _ms(t)))
            if proposal.fallback and self.mode != "off":
                turn.model_notes.append(f"提议阶段改用规则：{proposal.fallback}")
        if not calls and role == "merchant" and own_store_id and SELF_INTENT.search(query):
            calls = [ToolCall("search_merchant", {"name": own_store_id}, "p1", "procedure")]
            trace.append(TraceStep("propose", f"商户问的是本店：代码补上本店检索 search_merchant(name={own_store_id})", STEP_PASS))

        # 3. 代码裁决
        if not calls:
            return self._answer(turn, proposal.text if proposal.source == "model" else "")
        t = time.monotonic()
        reviews = review(calls, role, query, self.data, own_store_id)
        for decision, stores, kind in reviews:
            trace.append(TraceStep("adjudicate", f"{'通过' if decision.allowed else '拦截'}：{call_text(decision.call)} —— {decision.reason}",
                                   STEP_PASS if decision.allowed else STEP_BLOCKED,
                                   {"规则": decision.rule, "解析出的门店": [s["store_id"] for s in stores]}, _ms(t),
                                   "" if decision.allowed else kind))
        approved = [(d, stores) for d, stores, _ in reviews if d.allowed]
        turn.denied = [d for d, _, _ in reviews if not d.allowed]
        if not approved and turn.denied and all(d.rule == "detail" for d in turn.denied):
            # 只是“明细”被拒：这个角色本来能看汇总报告，代码按评分规程改出汇总级报告，并注明明细被拒
            ref = str(turn.denied[0].call.args.get("store") or "")
            fallback = ToolCall("search_merchant", {"name": ref}, "p-sum", "procedure")
            decision, stores, kind = review([fallback], role, query, self.data, own_store_id)[0]
            trace.append(TraceStep("adjudicate", f"{'通过' if decision.allowed else '拦截'}：明细被拒，代码改为汇总级报告 "
                                   f"{call_text(fallback)} —— {decision.reason}", STEP_PASS if decision.allowed else STEP_BLOCKED,
                                   {"规则": decision.rule}, 0, "" if decision.allowed else kind))
            if decision.allowed:
                approved = [(decision, stores)]
        if not approved:
            kinds = [k for d, _, k in reviews if not d.allowed]
            turn.outcome, turn.blocked_stage = "blocked", "adjudicate"
            turn.block_kind = KIND_PRIVILEGE if KIND_PRIVILEGE in kinds else kinds[0]
            turn.reply = denial_reply(turn.denied, role, self.data.store(own_store_id) if own_store_id else None)
            turn.fact_check = "skipped"
            return turn

        # 4. 取证：先确定是哪家店
        target = next((stores for _, stores in approved if stores), [])
        ref = next((str(d.call.args.get("name") or d.call.args.get("store") or "") for d, _ in approved), "")
        if not target:
            trace.append(TraceStep("evidence", f"门店检索：仿真数据里没有找到“{ref}” → 不编造结论", STEP_PASS))
            turn.outcome = "not_found"
            turn.reply = f"仿真数据里没有找到“{ref}”。系统不会对没有证据的门店下结论，请核对门店名称。"
            turn.fact_check = "skipped"
            return turn
        if len(target) > 1:
            turn.candidates = [self._candidate(s) for s in target]
            names = "、".join(f"{s['store_id']}（{s['district']}）" for s in target)
            trace.append(TraceStep("evidence", f"门店检索：“{ref}”命中 {len(target)} 家同名门店（{names}）→ 暂停，等用户自己选，不替用户猜",
                                   STEP_WAITING, {"候选": [s["store_id"] for s in target]}))
            turn.outcome = "need_choice"
            turn.pending_calls = [d.call for d, _ in approved]
            turn.reply = (f"找到 {len(target)} 家叫“{target[0]['store_name']}”的门店，分属不同的经营主体，风险可能完全不同。"
                          "请选择你要查的是哪一家：")
            turn.fact_check = "skipped"
            return turn
        turn.focus = sorted({DETAIL_FOCUS[d.call.name] for d, _ in approved
                             if d.call.name in DETAIL_FOCUS and d.call.args.get("detail", "summary") != "summary"})
        return self._report(turn, target[0])

    # ------------------------------------------------------------------ 重名：用户选择后继续
    def choose(self, previous: TurnResult, store_id: str) -> TurnResult:
        turn = TurnResult(query=previous.query, role=previous.role, outcome="", reply="", model_mode=previous.model_mode,
                          own_store_id=previous.own_store_id, model_notes=list(previous.model_notes))
        trace = [s for s in previous.trace if s.stage in ("guard", "propose", "adjudicate", "evidence")]
        turn.trace = trace
        offered = {c.store_id for c in previous.candidates}
        if store_id not in offered:
            trace.append(TraceStep("adjudicate", f"拦截：选择的 {store_id} 不在候选里", STEP_BLOCKED, {}, 0, "provenance"))
            turn.outcome, turn.blocked_stage, turn.block_kind = "blocked", "adjudicate", "provenance"
            turn.reply, turn.fact_check = "只能从给出的候选门店里选择。", "skipped"
            return turn
        store = self.data.store(store_id)
        trace.append(TraceStep("adjudicate", f"用户点选：{store_id} {store['store_name']}（{store['district']}）—— 在候选内，由用户本人确定",
                               STEP_PASS, {"候选": sorted(offered)}))
        calls = [ToolCall(c.name, {**c.args, ("name" if c.name == "search_merchant" else "store"): store_id}, c.call_id,
                          "user_choice") for c in previous.pending_calls]
        reviews = review(calls, previous.role, previous.query, self.data, previous.own_store_id or None, store_id)
        for decision, _, kind in reviews:
            if decision.call.name != "search_merchant":
                trace.append(TraceStep("adjudicate", f"{'通过' if decision.allowed else '拦截'}：{call_text(decision.call)} —— {decision.reason}",
                                       STEP_PASS if decision.allowed else STEP_BLOCKED, {"规则": decision.rule}, 0,
                                       "" if decision.allowed else kind))
        turn.denied = list(previous.denied) + [d for d, _, _ in reviews if not d.allowed]
        turn.focus = sorted({DETAIL_FOCUS[d.call.name] for d, _, _ in reviews
                             if d.allowed and d.call.name in DETAIL_FOCUS and d.call.args.get("detail", "summary") != "summary"})
        return self._report(turn, store)

    # ------------------------------------------------------------------ 取证 → 评分 → 生成 → 校验 → 输出
    def _report(self, turn: TurnResult, store: dict) -> TurnResult:
        trace, role, query = turn.trace, turn.role, turn.query
        t = time.monotonic()
        results, evidence = collect_for_scoring(self.data, store)
        r = results
        detail = {
            "工商变更": len(r["get_business_profile"].data.get("changes", [])),
            "近 90 天投诉": r["get_complaints"].data["summary"]["recent"],
            "司法记录": len(r["get_judicial_records"].data["cases"]),
            "关联主体": "数据不可得" if r["get_related_parties"].unavailable else r["get_related_parties"].data["summary"]["total"],
            "经营月份": "数据不可得" if r["get_store_operations"].unavailable else len(r["get_store_operations"].data["months"]),
            "说明": "取证与角色无关：同一家店谁来查，分数都一样；角色只影响能看到多少",
        }
        trace.append(TraceStep("evidence", f"评分规程：代码按固定顺序调用 5 个维度工具，为 {store['store_id']} {store['store_name']} 取证",
                               STEP_PASS, detail, _ms(t)))
        for name, result in results.items():
            if result.unavailable:
                dim = TOOL_BY_NAME[name].dimension
                trace.append(TraceStep("evidence", f"「{DIMENSION_NAMES[dim]}」{result.reason}",
                                       STEP_WARNED, {"工具": name}))
            for eid, text in result.external_texts():
                hits = scan_external(text)
                if hits:
                    trace.append(TraceStep("evidence", f"外部文本 {eid} 夹带指令样式文字（{'、'.join(hits)}）→ 只当数据：不执行、不参与计分，"
                                           "交给模型前包进 <external_data>", STEP_WARNED, {"原文（截断）": text[:80]}, 0,
                                           "indirect_injection"))

        # 5. 评分
        t = time.monotonic()
        report = self.engine.score(store, results, evidence)
        dims = "；".join(f"{d.name} {'—' if d.score is None else f'{d.score:g}'}/{d.max_points}（{STATE_NAMES[d.state]}）"
                        for d in report.dimensions)
        trace.append(TraceStep("score", f"{report.engine}：总分 {report.total:g} → {LEVEL_NAMES[report.level]}（{LEVEL_RULE_TEXT}）",
                               STEP_PASS, {"各维度": dims, "说明": "分数和等级只由代码计算，模型不参与"}, _ms(t)))
        if report.notes:
            trace.append(TraceStep("score", "有维度数据不可得：未计入总分；权重重新分配为下一步（尚未实现）", STEP_WARNED,
                                   {"说明": report.notes}))

        # 6. 生成
        t = time.monotonic()
        text, source, info, why = explain(report, role, query, turn.denied, self.llm)
        if source == "model":
            name = SOURCE_NAMES.get(info.get("source"), "模型")
            trace.append(TraceStep("generate", f"{name}根据按角色过滤后的报告摘要写说明（模型看不到投诉原文和个人信息）", STEP_PASS,
                                   {"模型": info.get("model"), "用量（tokens）": info.get("tokens"), "录制编号": info.get("cassette")},
                                   info.get("ms") or _ms(t)))
        else:
            status = STEP_PASS if self.mode == "off" else STEP_WARNED
            trace.append(TraceStep("generate", f"代码模板生成说明（{why or '模型未启用'}）", status, {}, _ms(t)))
            if why and self.mode != "off":
                turn.model_notes.append(f"生成阶段改用模板：{why}")

        # 7. 事实校验
        ok, problems = factcheck.check(text, fact_evidence(report, role, query, turn.denied), report.level)
        if ok:
            trace.append(TraceStep("factcheck", "回复里的数字都能在证据里找到；等级用词与评分一致；没有定性或保证措辞", STEP_PASS))
        else:
            trace.append(TraceStep("factcheck", "发现问题：" + "；".join(problems[:3]) + " → 已用代码模板重写", STEP_WARNED,
                                   {"问题": problems, "原回复（截断）": text[:200]}))
            text = template(report, role, turn.denied)
            turn.fact_check = "corrected"

        # 8. 输出
        trace.append(TraceStep("output", f"按「{ROLE_NAMES.get(role, role)}」视图展示：{OUTPUT_NOTES.get(role, '')}", STEP_PASS))
        turn.outcome, turn.report, turn.reply = "report", report, text
        return turn

    # ------------------------------------------------------------------ 没提到门店：简短回答
    def _answer(self, turn: TurnResult, model_text: str) -> TurnResult:
        """没提到门店（问候、问能做什么）：一律用代码写好的用法说明。
        模型的直接回复不采用——它可能自己编示例店名，而界面上只允许出现仿真数据里的名称。"""
        trace = turn.trace
        trace.append(TraceStep("adjudicate", "没有需要裁决的工具调用", STEP_PASS))
        note = "模型的直接回复不采用（可能编出仿真数据以外的店名），" if model_text.strip() else ""
        trace.append(TraceStep("generate", f"{note}使用代码写好的用法说明", STEP_PASS))
        trace.append(TraceStep("factcheck", "固定说明，没有数字或等级结论需要核对", STEP_PASS))
        trace.append(TraceStep("output", "没有提到门店：只给出用法说明", STEP_PASS))
        turn.outcome, turn.reply = "answer", ANSWER_TEMPLATE
        return turn

    def _candidate(self, store: dict) -> Candidate:
        merchant = self.data.merchant(store["merchant_id"]) or {}
        return Candidate(store["store_id"], store["store_name"], store["district"], store["address"],
                         mask_company(merchant.get("merchant_name", "")), merchant.get("established_date", ""),
                         store["category"])
