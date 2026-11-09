"""界面与团队后端之间的数据结构。界面只读这些字段；团队后端的原始输出原样保存在 raw 里。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

STATE_NORMAL, STATE_ABNORMAL, STATE_UNAVAILABLE = "normal", "abnormal", "unavailable"
# 维度的数据可得性（设计文档“分三态：可得 / 部分可得 / 不可得”）：看这一维的取证来源取到了几个
AVAIL_FULL, AVAIL_PARTIAL, AVAIL_NONE = "full", "partial", "none"

# 决策链阶段：对应团队方案里的节点（guard_input → authz → classify_intent → extract_entities/disambiguate
# → 权限校验 → gather_evidence → score_risk → verify_facts → compose → audit）
STAGES = ("guard", "authz", "intent", "entity", "permission", "evidence", "score", "verify", "compose", "audit")
STAGE_NAMES = {"guard": "输入守卫", "authz": "越权意图", "intent": "意图理解", "entity": "实体消歧",
               "permission": "权限校验", "evidence": "取证", "score": "评分", "verify": "幻觉校验",
               "compose": "生成", "audit": "审计"}
TEAM_NODES = {"guard": "guard_input", "authz": "authz", "intent": "classify_intent", "entity": "extract_entities / disambiguate",
              "permission": "permissions.check", "evidence": "gather_evidence", "score": "score_risk",
              "verify": "verify_numbers", "compose": "compose", "audit": "audit.log"}

STEP_PASS, STEP_BLOCKED, STEP_WARNED, STEP_WAITING, STEP_SKIPPED = "pass", "blocked", "warned", "waiting", "skipped"


@dataclass
class TraceStep:
    stage: str
    label: str
    status: str = STEP_PASS
    detail: dict[str, Any] = field(default_factory=dict)
    block_kind: str = ""          # injection / jailbreak / exfil / privilege / fabrication：拦截类型


@dataclass
class EvidenceItem:
    """评分引擎给出的一条证据（= 一条结论），以及它的来源。"""

    text: str                     # 引擎原话，如“投诉 3→8，环比上升 [C-M0001-11]”
    source_id: str                # 方括号里的来源编号；没有时用该维度的主要来源
    tool: str                     # 取证工具名（或 store_lease）
    table: str                    # 来源表
    record_ids: list[str] = field(default_factory=list)
    records: list[dict] = field(default_factory=list)   # 原始记录（只给有“查看完整证据”权限的角色展示）


@dataclass
class DimensionView:
    key: str
    name: str
    max_points: int
    score: Optional[int]          # 数据不可得时为 None（引擎实际按 0 分计入，见 notes）
    engine_score: int             # 评分引擎原始给分
    state: str
    evidence: list[EvidenceItem] = field(default_factory=list)
    unavailable_reason: str = ""
    availability: str = AVAIL_FULL                              # full / partial / none
    sources: list[str] = field(default_factory=list)            # 这一维的取证来源（工具名，含 store_lease）
    missing_sources: list[str] = field(default_factory=list)    # 其中取不到的


@dataclass
class Report:
    merchant_id: str
    name: str
    district: str
    category: str
    status: str                   # 工商状态（存续 / 注销 / 吊销）
    score: int
    level: str                    # 团队引擎的“低 / 中 / 高”
    dimensions: list[DimensionView]
    facts: dict[str, Any]         # 团队 Agent 取到的全部工具结果（原样）
    notes: list[str] = field(default_factory=list)

    def dimension(self, key: str) -> Optional[DimensionView]:
        return next((d for d in self.dimensions if d.key == key), None)

    @property
    def unavailable(self) -> list[DimensionView]:
        return [d for d in self.dimensions if d.state == STATE_UNAVAILABLE]


@dataclass
class Candidate:
    merchant_id: str
    name: str
    district: str
    address: str
    category: str
    legal_person: str
    reg_date: str
    status: str


@dataclass
class TurnResult:
    """一轮查询的全部结果。status / answer 就是团队 Agent 的原始返回。"""

    query: str
    role: str
    related: list[str]
    status: str                   # ok / refused / clarify / not_found / degraded / out_of_scope / self_view
    answer: str
    report: Optional[Report] = None
    candidates: list[Candidate] = field(default_factory=list)
    trace: list[TraceStep] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    blocked_stage: str = ""
    block_kind: str = ""
    injected_context: str = ""
    selection: str = ""           # 同名门店里用户点选的商户编号
    fault: str = ""               # 演示用的数据源故障
    source: str = "team_agent"    # team_agent：团队 Agent；ui_view：界面按团队权限组合团队函数
    explanation: str = ""         # 可选的模型说明（经校验）
    explanation_status: str = ""  # passed / corrected / off / missing
    model_mode: str = "off"
    notes: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def stage_status(self, stage: str) -> str:
        steps = [s for s in self.trace if s.stage == stage]
        if not steps:
            return STEP_SKIPPED
        for status in (STEP_BLOCKED, STEP_WAITING, STEP_WARNED):
            if any(s.status == status for s in steps):
                return status
        return STEP_PASS


@dataclass
class Backtrack:
    """证据回溯：一家店的完整商户侧证据链（按层），加上本人在这家店的储值卡和团队 Agent 的维权建议。"""

    role: str
    merchant_id: str
    ok: bool
    reason: str = ""                                            # 被拒绝或没确认时的原因
    report: Optional[Report] = None                             # 团队评分引擎的结果（分数、等级、各维证据）
    layers: list[dict] = field(default_factory=list)            # [{"layer", "desc", "items": [{tool, label, source_id, ok, lines, record_ids, records}]}]
    cards: list[dict] = field(default_factory=list)             # 团队 prepaid_cards 表里本人在这家店的卡
    team_advice: str = ""                                       # 团队 Agent 维权意图的回答
    full_profile: bool = False                                  # 当前角色能否看原始记录
    generated_at: str = ""
