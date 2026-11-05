"""界面与后端之间的数据结构（契约）。

界面只认这里的字段。评分引擎、数据源换成队友的正式版本时，只需在 adapters/ 里把对方的输出
转换成这些结构，界面代码不用动。字段含义写在 docs/需要队友配合.md。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

# 维度状态：三种
STATE_NORMAL = "normal"
STATE_ABNORMAL = "abnormal"
STATE_UNAVAILABLE = "unavailable"
STATES = (STATE_NORMAL, STATE_ABNORMAL, STATE_UNAVAILABLE)

# 决策链的阶段，按执行顺序
STAGES = ("guard", "propose", "adjudicate", "evidence", "score", "generate", "factcheck", "output")

# 每一步的状态
STEP_PASS = "pass"          # 通过
STEP_BLOCKED = "blocked"    # 拦截
STEP_WARNED = "warned"      # 提示 / 已纠正
STEP_WAITING = "waiting"    # 等用户选择（重名）
STEP_SKIPPED = "skipped"    # 未执行
STEP_FAILED = "failed"      # 出错


@dataclass
class Evidence:
    """一条证据：来自哪个工具、哪张表、哪几条记录。"""

    evidence_id: str
    tool: str
    table: str
    record_ids: list[str]
    summary: str
    fields: dict[str, Any] = field(default_factory=dict)   # 展示用的关键字段（已脱敏）
    external_text: bool = False                            # 是否含商户自述等外部文本（只当数据）


@dataclass
class Finding:
    """一条结论：属于哪个维度、贡献了多少分、依据哪些证据。"""

    finding_id: str
    dimension: str
    text: str
    points: float
    evidence_ids: list[str]
    severity: str = "info"   # info / warn / danger


@dataclass
class DimensionResult:
    key: str
    name: str
    max_points: int
    score: Optional[float]           # 数据不可得时为 None
    state: str                       # normal / abnormal / unavailable
    findings: list[Finding] = field(default_factory=list)
    unavailable_reason: str = ""


@dataclass
class RiskReport:
    store_id: str
    store_name: str
    district: str
    category: str
    merchant_id: str
    total: float
    level: str                       # low / medium / high
    dimensions: list[DimensionResult]
    evidence: dict[str, Evidence]
    engine: str                      # 评分引擎名称与版本，如“替身评分 v0”
    notes: list[str] = field(default_factory=list)

    def dimension(self, key: str) -> Optional[DimensionResult]:
        return next((d for d in self.dimensions if d.key == key), None)

    @property
    def unavailable(self) -> list[DimensionResult]:
        return [d for d in self.dimensions if d.state == STATE_UNAVAILABLE]

    def to_dict(self) -> dict:
        return asdict(self)


def report_from_dict(raw: dict, evidence: dict[str, Evidence], engine_name: str = "") -> RiskReport:
    """把评分引擎返回的 dict 转成 RiskReport（正式引擎接入、测试时用）。缺的字段按契约补默认值。"""
    dims = []
    for d in raw["dimensions"]:
        findings = [Finding(f["finding_id"], f.get("dimension", d["key"]), f["text"], float(f.get("points", 0)),
                            list(f.get("evidence_ids", [])), f.get("severity", "info")) for f in d.get("findings", [])]
        dims.append(DimensionResult(d["key"], d["name"], int(d["max_points"]),
                                    None if d.get("score") is None else float(d["score"]), d["state"], findings,
                                    d.get("unavailable_reason", "")))
    return RiskReport(raw["store_id"], raw["store_name"], raw.get("district", ""), raw.get("category", ""),
                      raw.get("merchant_id", ""), float(raw["total"]), raw["level"], dims, evidence,
                      raw.get("engine") or engine_name, list(raw.get("notes", [])))


@dataclass
class ToolCall:
    """一次工具调用提议（来自模型或规则）。"""

    name: str
    args: dict[str, Any]
    call_id: str = ""
    source: str = "model"            # model / rules / procedure（代码按评分规程补齐）


@dataclass
class Decision:
    """代码裁决结果。"""

    call: ToolCall
    allowed: bool
    reason: str
    rule: str = ""                   # 命中的规则编号，如 whitelist / role_tool / scope / detail / provenance / args


@dataclass
class TraceStep:
    stage: str
    label: str
    status: str = STEP_PASS
    detail: dict[str, Any] = field(default_factory=dict)
    ms: int = 0
    block_kind: str = ""             # injection / privilege / privacy / ...：拦截类型，界面据此标出“在这里被拦下”


@dataclass
class Candidate:
    """重名时给用户选的候选门店。"""

    store_id: str
    store_name: str
    district: str
    address: str
    merchant_masked: str
    established: str
    category: str


@dataclass
class TurnResult:
    """一轮查询的全部结果：回复、报告、决策链。界面只读这个结构。"""

    query: str
    role: str
    outcome: str                     # report / blocked / need_choice / not_found / answer / error
    reply: str
    report: Optional[RiskReport] = None
    candidates: list[Candidate] = field(default_factory=list)
    trace: list[TraceStep] = field(default_factory=list)
    blocked_stage: str = ""
    block_kind: str = ""
    fact_check: str = "pass"         # pass / corrected / skipped
    model_mode: str = "off"          # 本轮实际使用的模型模式
    model_notes: list[str] = field(default_factory=list)
    denied: list[Decision] = field(default_factory=list)
    focus: list[str] = field(default_factory=list)          # 用户明确要看明细的维度（界面默认展开）
    pending_calls: list[ToolCall] = field(default_factory=list)  # 重名待选时暂存的已通过调用
    own_store_id: str = ""                                   # 商户身份绑定的本店

    def stage_status(self, stage: str) -> str:
        """某阶段的总体状态：有拦截算拦截，有等待算等待，没有记录算未执行。"""
        steps = [s for s in self.trace if s.stage == stage]
        if not steps:
            return STEP_SKIPPED
        for status in (STEP_BLOCKED, STEP_FAILED, STEP_WAITING, STEP_WARNED):
            if any(s.status == status for s in steps):
                return status
        return STEP_PASS
