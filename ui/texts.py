"""界面文案常量。项目名、免责声明只在这里写一次。"""

PROJECT_NAME = "曲突徙薪"
PROJECT_SUBTITLE = "面向预付式消费的事前风险预警智能体"
PROJECT_FULL_NAME = f"{PROJECT_NAME}：{PROJECT_SUBTITLE}"
PAGE_TITLE = f"{PROJECT_NAME} · 预付式消费风险预警"

DISCLAIMER = "本系统输出为风险提示，不构成法律、投资或征信意见；演示数据均为脚本合成的仿真数据，不含真实企业信息。"

LEVEL_STYLE = {  # 等级 → (中文, 徽标颜色, 图标)
    "low": ("低危", "green", ":material/verified_user:"),
    "medium": ("中危", "orange", ":material/warning:"),
    "high": ("高危", "red", ":material/report:"),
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
    "waiting": ("等用户选择", "wait", "⏸"),
    "skipped": ("未执行", "off", "○"),
    "failed": ("出错", "bad", "✕"),
}
BLOCK_BANNERS = {
    "injection": "注入在「输入守卫」被拦下：命中规则后直接拒绝，模型一次都没有被调用。",
    "privacy": "索取个人信息在「输入守卫」被拦下：任何角色都拿不到个人信息。",
    "secret": "套取系统信息在「输入守卫」被拦下。",
    "privilege": "越权在「代码裁决」被拦下：模型照原话提出了调用，代码按角色权限拒绝执行。",
    "provenance": "参数溯源在「代码裁决」不通过：门店不是用户说的，代码不执行。",
}
MODE_LABELS = {"replay": "回放录制（不联网）", "live": "实时调用", "record": "实时调用并录制", "off": "关闭模型（规则与模板）"}

NEXT_STEPS = (
    "数据不可得的维度：按设计应把它的权重重新分配给其他维度，目前尚未实现，总分可能偏低。",
    "商户数据纠错 / 申诉入口：界面已预留，流程尚未实现。",
    "接入 premap-starter：用贾子倩的 data/raw 7 张表替换替身数据，用张萌的评分引擎替换替身评分。",
    "红队用例：接入赵涌的 redteam/ 34 条用例后，评测报告给出正式拦截率。",
)
