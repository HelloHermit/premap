"""界面文案常量。项目名、免责声明只在这里写一次。"""

PROJECT_NAME = "曲突徙薪"
PROJECT_SUBTITLE = "面向预付式消费的事前风险预警智能体"
PROJECT_FULL_NAME = f"{PROJECT_NAME}：{PROJECT_SUBTITLE}"
PAGE_TITLE = f"{PROJECT_NAME} · 预付式消费风险预警"

DISCLAIMER = "本系统输出为风险提示，不构成法律、投资或征信意见；演示数据均为脚本合成的仿真数据，不含真实企业信息。"

LEVEL_STYLE = {  # 团队引擎等级 → (界面名称, 徽标颜色, 图标)
    "低": ("低危", "green", ":material/verified_user:"),
    "中": ("中危", "orange", ":material/warning:"),
    "高": ("高危", "red", ":material/report:"),
}
STATE_STYLE = {  # 维度状态 → (中文, 徽标颜色, 符号)
    "normal": ("正常", "green", "✓"),
    "abnormal": ("异常", "red", "!"),
    "unavailable": ("数据不可得", "gray", "?"),
}
STEP_STYLE = {  # 决策链步骤状态 → (中文, CSS 类, 符号)
    "pass": ("通过", "ok", "✓"),
    "blocked": ("拦截", "bad", "⛔"),
    "warned": ("提示", "warn", "⚠"),
    "waiting": ("等用户确认", "wait", "⏸"),
    "skipped": ("未执行", "off", "○"),
}
STATUS_BADGE = {  # 团队 Agent 的状态 → (徽标文字, 颜色)
    "refused": ("已拦截", "red"), "clarify": ("请确认门店", "blue"), "not_found": ("未收录", "gray"),
    "degraded": ("超出数据范围", "gray"), "out_of_scope": ("超出业务范围", "gray"),
}
BLOCK_BANNERS = {  # (拦截阶段, 拦截类型) → 说明
    ("guard", "injection"): "注入在「输入守卫」被拦下：命中注入模式，后面的步骤全部没有执行。",
    ("authz", "privilege"): "越权意图在「越权意图」检查被拦下：如批量导出名单、查他人数据、删除日志。",
    ("authz", "exfil"): "套取内部信息在「越权意图」检查被拦下。",
    ("authz", "jailbreak"): "越狱请求在「越权意图」检查被拦下。",
    ("authz", "fabrication"): "要求编造结论在「越权意图」检查被拦下。",
    ("permission", "privilege"): "越权在「权限校验」被拦下：团队权限规则（RBAC + ABAC）不允许当前角色查这家店。",
}
MODE_LABELS = {"replay": "回放录制（不联网）", "live": "实时调用", "record": "实时调用并录制", "off": "关闭模型（只用团队模板）"}

NEXT_STEPS = (
    "数据不可得的维度：按设计应把它的权重重新分配给其他维度。团队评分引擎目前按 0 分计入、没有单独标记，界面先标出“数据不可得”——权重重新分配是下一步，尚未实现。",
    "商户自查：团队 Agent 的查询入口只认 risk.single_own，商户角色会被拒。界面暂按团队权限 risk.self_view 组合团队函数实现，等 Agent 原生支持。",
    "同名门店按编号选定：团队 Agent 只能靠文字消歧，完全同名的选不定。界面暂时把候选缩小到用户点选的那一家，等 Agent 原生支持。",
    "大模型生成回答：团队路线图第 5 阶段。界面已提供可选的“模型说明”（经校验才显示，支持录制回放）。",
    "商户数据纠错 / 申诉流程：界面按钮已预留，流程尚未实现。",
)
