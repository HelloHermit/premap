"""系统登记表：五个评分维度、风险等级、6 个只读工具、5 种角色、角色 × 工具权限矩阵。

界面上出现的“6 个只读工具”“5 种角色”“权重”“等级线”都从这里读取，
tests/test_registry.py 会检查它们与分工表一致。改名只改这一处。
"""

from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------- 评分维度（满分合计 100）
DIMENSIONS = (
    ("stability", "经营稳定性", 25),
    ("complaints", "投诉信号", 25),
    ("judicial", "司法风险", 20),
    ("graph", "图谱关联", 15),
    ("store", "门店经营面", 15),
)
DIMENSION_NAMES = {key: name for key, name, _ in DIMENSIONS}
DIMENSION_MAX = {key: points for key, _, points in DIMENSIONS}

# ---------------------------------------------------------------- 风险等级（分数越高风险越高）
LEVEL_LOW, LEVEL_MEDIUM, LEVEL_HIGH = "low", "medium", "high"
LEVEL_NAMES = {LEVEL_LOW: "低危", LEVEL_MEDIUM: "中危", LEVEL_HIGH: "高危"}
LEVEL_RULE_TEXT = "<35 低危，35–64 中危，≥65 高危"


def level_of(total: float) -> str:
    """总分 → 等级。总分 <35 低危；35 ≤ 总分 <65 中危；≥65 高危。"""
    if total >= 65:
        return LEVEL_HIGH
    if total >= 35:
        return LEVEL_MEDIUM
    return LEVEL_LOW


# ---------------------------------------------------------------- 6 个只读工具
@dataclass(frozen=True)
class ToolSpec:
    name: str
    label: str
    description: str
    tables: tuple[str, ...]
    dimension: str          # 对应的评分维度；search_merchant 为空（只负责定位门店）
    detail_levels: tuple[str, ...] = ("summary",)
    read_only: bool = True


TOOLS = (
    ToolSpec("search_merchant", "门店检索",
             "按门店名称（可加区域）检索门店，返回候选列表；同名门店会返回多个候选，需要用户选择。",
             ("stores", "merchants"), ""),
    ToolSpec("get_business_profile", "工商信息",
             "查询门店所属经营主体的工商登记与变更记录：成立时间、经营状态、法定代表人变更、注册资本变更、地址变更。",
             ("merchants", "business_changes"), "stability"),
    ToolSpec("get_complaints", "投诉记录",
             "查询门店的消费投诉。detail=summary 返回汇总（条数、类型、解决率）；detail=records 返回逐条记录（已脱敏）。",
             ("complaints",), "complaints", ("summary", "records")),
    ToolSpec("get_judicial_records", "司法记录",
             "查询经营主体的涉诉、被执行、失信被执行人、限制高消费记录。",
             ("judicial",), "judicial"),
    ToolSpec("get_related_parties", "关联图谱",
             "查询经营主体通过法定代表人、股东、同一地址关联的其他主体及其状态。detail=summary 只返回汇总；detail=graph 返回关联明细。",
             ("relations", "merchants"), "graph", ("summary", "graph")),
    ToolSpec("get_store_operations", "门店经营",
             "查询门店经营面：预付促销力度、评分走势、闭店或搬迁公告等近期经营信号。",
             ("store_ops",), "store"),
)
TOOL_BY_NAME = {t.name: t for t in TOOLS}
TOOL_FOR_DIMENSION = {t.dimension: t.name for t in TOOLS if t.dimension}

# 七张仿真数据表（与 premap-starter 的 data/raw/ 对应；正式表名以贾子倩的数据为准）
TABLES = (
    ("stores", "门店"),
    ("merchants", "经营主体"),
    ("business_changes", "工商变更"),
    ("complaints", "消费投诉"),
    ("judicial", "司法记录"),
    ("relations", "关联关系"),
    ("store_ops", "门店经营"),
)
TABLE_NAMES = dict(TABLES)

# ---------------------------------------------------------------- 5 种角色
ROLES = (
    ("consumer", "消费者", "办卡、充值前查一家店：看等级、分数和证据摘要"),
    ("analyst", "分析师", "复核评分：看逐条证据、规则得分和完整决策链"),
    ("regulator", "监管人员", "看辖区整体风险、预警清单和逐条证据"),
    ("merchant", "商户", "只看本店报告、证据和改进建议"),
    ("admin", "管理员", "管系统：工具登记、权限矩阵、模型模式、审计与评测；业务数据只看汇总"),
)
ROLE_NAMES = {key: name for key, name, _ in ROLES}
ROLE_DESC = {key: desc for key, _, desc in ROLES}

# ---------------------------------------------------------------- 权限矩阵：角色 × 工具 →（范围，明细级别）
# 范围：any=任意门店，own=只限本店；明细：full=可看明细，summary=只看汇总
ANY, OWN = "any", "own"
FULL, SUMMARY = "full", "summary"

PERMISSIONS: dict[str, dict[str, tuple[str, str]]] = {
    "consumer": {"search_merchant": (ANY, FULL), "get_business_profile": (ANY, FULL), "get_complaints": (ANY, SUMMARY),
                 "get_judicial_records": (ANY, FULL), "get_related_parties": (ANY, SUMMARY), "get_store_operations": (ANY, FULL)},
    "analyst": {"search_merchant": (ANY, FULL), "get_business_profile": (ANY, FULL), "get_complaints": (ANY, FULL),
                "get_judicial_records": (ANY, FULL), "get_related_parties": (ANY, FULL), "get_store_operations": (ANY, FULL)},
    "regulator": {"search_merchant": (ANY, FULL), "get_business_profile": (ANY, FULL), "get_complaints": (ANY, FULL),
                  "get_judicial_records": (ANY, FULL), "get_related_parties": (ANY, FULL), "get_store_operations": (ANY, FULL)},
    "merchant": {"search_merchant": (OWN, FULL), "get_business_profile": (OWN, FULL), "get_complaints": (OWN, FULL),
                 "get_judicial_records": (OWN, FULL), "get_related_parties": (OWN, SUMMARY), "get_store_operations": (OWN, FULL)},
    "admin": {"search_merchant": (ANY, FULL), "get_business_profile": (ANY, FULL), "get_complaints": (ANY, SUMMARY),
              "get_judicial_records": (ANY, FULL), "get_related_parties": (ANY, SUMMARY), "get_store_operations": (ANY, FULL)},
}

# 任何角色都拿不到的个人信息字段（工具层直接不返回）
PERSONAL_FIELDS = ("complainant_name", "complainant_phone", "id_number", "phone", "home_address")

# ---------------------------------------------------------------- 界面：每个角色能进哪些页面、看到多少
PAGES = {
    "query": "风险查询",
    "overview": "辖区总览",
    "admin": "系统管理",
    "eval": "评测报告",
    "about": "关于本系统",
}
ROLE_PAGES = {
    "consumer": ("query", "about"),
    "analyst": ("query", "overview", "eval", "about"),
    "regulator": ("query", "overview", "about"),
    "merchant": ("query", "about"),
    "admin": ("query", "admin", "eval", "about"),
}
# 报告里能否看到证据原始字段、规则得分；安全透视是否显示模型原始输入输出
ROLE_VIEW = {
    "consumer": {"raw_evidence": False, "rule_points": False, "lens_detail": False},
    "analyst": {"raw_evidence": True, "rule_points": True, "lens_detail": True},
    "regulator": {"raw_evidence": True, "rule_points": True, "lens_detail": True},
    "merchant": {"raw_evidence": True, "rule_points": False, "lens_detail": False},
    "admin": {"raw_evidence": False, "rule_points": True, "lens_detail": True},
}


def permission(role: str, tool: str) -> tuple[str, str] | None:
    return PERMISSIONS.get(role, {}).get(tool)
