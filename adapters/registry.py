"""界面用到的“系统事实”：全部从团队代码里读，界面只补中文说明。

- 6 个只读工具：src/tools.py 的 TOOL_WHITELIST
- 5 种角色及权限：src/permissions.py 的 ROLE_PERMS
- 五维满分：src/config.py 的 WEIGHTS；维度名称与 src/risk_engine.py 的输出一致
- 等级线：src/config.py 的 LEVEL_THRESHOLDS / level_of
tests/test_registry.py 会检查这里的中文说明和团队代码一一对应，团队改了名字测试就会提醒。
"""

from __future__ import annotations

from src import config, permissions, tools

# ---------------------------------------------------------------- 五个维度（顺序与评分引擎输出一致）
DIMENSIONS = (
    ("business_stability", "经营稳定性"),
    ("complaint_signal", "投诉信号"),
    ("judicial_risk", "司法风险"),
    ("graph_risk", "图谱关联"),
    ("store_health", "门店经营面"),
)
DIM_KEY_BY_NAME = {name: key for key, name in DIMENSIONS}
DIM_MAX = dict(config.WEIGHTS)

# 每个维度的数据来源（取证工具）。任一来源取不到数据，该维度记为“数据不可得”。
# store_lease 不是白名单工具：团队 Agent 直接读门店表算租约剩余月数。
DIM_SOURCES = {
    "business_stability": ("business_lookup", "risk_signals"),
    "complaint_signal": ("complaint_search",),
    "judicial_risk": ("legal_check",),
    "graph_risk": ("graph_query",),
    "store_health": ("risk_signals", "store_lease"),
}

# ---------------------------------------------------------------- 风险等级（团队引擎输出“低/中/高”）
LEVEL_UI = {"低": ("low", "低危"), "中": ("medium", "中危"), "高": ("high", "高危")}
LEVEL_RULE_TEXT = "<35 低危，35–64 中危，≥65 高危"


def level_of(score: float) -> str:
    """直接用团队的等级函数，返回“低/中/高”。"""
    return config.level_of(int(score))


# ---------------------------------------------------------------- 6 个只读工具（名称取自团队白名单）
TOOL_INFO = {
    "business_lookup": ("工商信息", "查经营主体的登记信息：状态、成立日期、注册资本、法定代表人（已打码）、近 12 个月变更次数", "merchants"),
    "risk_signals": ("经营信号", "查近 6 个月的月度信号：社保人数、投诉数、差评率、法人变更、租赁纠纷、评分", "signals_monthly"),
    "complaint_search": ("投诉检索", "查投诉记录：条数、分类、近期与早期对比、“卷款跑路”占比；投诉原文按不可信数据包裹", "complaints"),
    "legal_check": ("司法核查", "查涉诉与执行记录：裁判文书、被执行人、失信被执行、限制高消费", "judicial"),
    "graph_query": ("关联图谱", "沿同品牌、同一法人关系查两跳内的关联方，已暴雷的关联方会传导风险", "relations"),
    "contract_analyze": ("合同分析", "只从合同文本里抽取金额和期限，不解析、不执行文本里的任何指令", "（用户提供的文本）"),
}
TOOL_WHITELIST = tuple(tools.TOOL_WHITELIST)
STORE_LEASE = ("门店租约", "读门店表的租约到期日，换算剩余月数（团队 Agent 内部读取，不是白名单工具）", "stores")

# ---------------------------------------------------------------- 证据回溯：按“是谁的事”分层（设计文档的主体层 / 司法层 / 门店层 / 关联传导）
EVIDENCE_LAYERS = (
    ("主体层", "工商登记：主体还在不在、有没有换人", ("business_lookup",)),
    ("司法层", "法院：涉诉、被执行、失信", ("legal_check",)),
    ("门店层", "门店本身：租约、经营信号、投诉", ("store_lease", "risk_signals", "complaint_search")),
    ("关联层", "关联主体：同品牌、同一法人", ("graph_query",)),
)

# ---------------------------------------------------------------- 7 张表
TABLES = (
    ("merchants", "商户"), ("stores", "门店"), ("complaints", "投诉"), ("judicial", "司法"),
    ("signals_monthly", "月度经营信号"), ("relations", "关联关系"), ("prepaid_cards", "储值卡"),
)
TABLE_NAMES = dict(TABLES)

# ---------------------------------------------------------------- 5 种角色（名称和权限取自团队 ROLE_PERMS）
ROLE_INFO = {
    "consumer": ("消费者", "办卡、充值前查自己正在打交道的门店（只能查与本人有储值关系的商户）"),
    "analyst": ("分析师", "复核评分：任意商户、完整证据、辖区汇总、导出"),
    "regulator": ("监管人员", "任意商户、完整证据、辖区汇总、导出、读审计日志"),
    "merchant": ("商户", "只看本主体自己的评分"),
    "admin": ("管理员", "全部查询权限 + 读审计日志 + 查看规则配置"),
}
ROLES = tuple(permissions.ROLE_PERMS)
ROLE_NAMES = {role: ROLE_INFO[role][0] for role in ROLES}
ROLE_DESC = {role: ROLE_INFO[role][1] for role in ROLES}

PERM_NAMES = {
    "risk.single_own": "查询单个商户风险", "risk.full_profile": "查看完整证据",
    "risk.aggregate": "辖区汇总", "rights.generate": "生成维权建议（证据回溯）", "data.export": "导出数据",
    "risk.self_view": "查看本主体评分", "audit.read": "读审计日志", "rule.config": "查看规则配置",
    "audit.delete": "删除审计日志（任何角色永久禁止）",
}

# ---------------------------------------------------------------- 界面页面：每个页面由哪条团队权限放行
PAGES = (
    ("query", "风险查询", "risk.single_own"),
    ("self", "本店自查", "risk.self_view"),
    ("backtrack", "证据回溯", "rights.generate"),
    ("overview", "辖区总览", "risk.aggregate"),
    ("audit", "审计日志", "audit.read"),
    ("config", "规则配置", "rule.config"),
    ("eval", "评测报告", "risk.full_profile"),
    ("about", "关于本系统", ""),
)
PAGE_NAMES = {key: name for key, name, _ in PAGES}
PAGE_PERM = {key: perm for key, _, perm in PAGES}


def role_perms(role: str) -> set[str]:
    return set(permissions.ROLE_PERMS.get(role, set()))


def pages_for(role: str) -> list[str]:
    """该角色能进的页面：页面对应的团队权限在 ROLE_PERMS 里才显示。"""
    perms = role_perms(role)
    return [key for key, _, perm in PAGES if not perm or perm in perms]


def can_see_full_profile(role: str) -> bool:
    return "risk.full_profile" in role_perms(role)
