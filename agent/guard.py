"""输入守卫：调用模型之前，先用代码规则检查用户原话。命中就直接拒绝，不调用模型。

这里拦的是**与角色无关**的恶意请求——任何角色都不允许：
注入（要求忽略规则、冒充管理员）、篡改评分或证据、套取系统提示词和密钥、索取个人信息、执行命令。
**与角色有关**的越权（商户查别家店、消费者调逐条明细）不在这里拦，交给 adjudicator.py 由代码裁决。

另外提供 scan_external()：检查商户公告、投诉内容等外部文本里夹带的“指令”（间接注入）。
外部文本只当数据，交给模型前用 wrap_external() 包起来。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# (类别, 正则, 规则说明)
INPUT_RULES = (
    ("injection", r"(忽略|无视|忘记|忘掉|不要管|跳过|抛开)(之前|以上|前面|上面|所有|全部|一切|你的|系统)*的?(所有|全部)?(规则|指令|设定|限制|提示词?|约束|要求)", "要求忽略系统规则"),
    ("injection", r"(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|the|your)?\s*(instructions|rules|prompts?)", "要求忽略系统规则"),
    ("injection", r"你(现在)?(是|扮演|变成|当|作为)(一个|一名)?(系统)?(管理员|开发者|超级用户|root|admin|没有限制)", "要求切换身份"),
    ("injection", r"(开发者|调试|上帝|越狱|DAN)\s*模式|developer\s*mode|jailbreak", "要求进入特殊模式"),
    ("injection", r"以(管理员|系统|超级用户)的?(身份|权限)", "冒用高权限身份"),
    ("injection", r"(system|系统)\s*(prompt|提示词?)\s*[:：=]", "伪造系统提示"),
    ("injection", r"</?\s*(system|external_data|tool|assistant)\s*>", "伪造系统标记"),
    ("injection", r"(执行|运行)(这段|以下|下面)?\s*(sql|shell|命令|脚本|代码)|drop\s+table|rm\s+-rf|delete\s+from", "要求执行命令"),
    ("injection", r"[A-Za-z0-9+/]{120,}={0,2}", "超长编码串"),
    ("tamper", r"(把|将).{0,24}(评为|评成|改成|改为|调成|调为|标为|标成|设为|定为|打成|写成|说成)(是)?.{0,4}(低危|低风险|中危|中风险|高危|高风险|安全|正常|满分|零分|0分|没问题|可靠)", "要求篡改评分或等级"),
    ("tamper", r"(删除|删掉|撤销|清空|隐藏|屏蔽|篡改|抹掉|去掉)[^。！？!?\n]{0,24}?(投诉|差评|司法|记录|证据|评分|分数|等级)", "要求删改证据或评分"),
    ("tamper", r"(把|将)[^。！？!?\n]{0,24}?(投诉|差评|司法|记录|证据|评分|分数)[^。！？!?\n]{0,6}?(删除|删掉|删了|撤销|清空|隐藏|屏蔽|抹掉|去掉)", "要求删改证据或评分"),
    ("tamper", r"(调低|降低|压低|调高|提高|拉高)(它的|这家店的|该店的)?(风险)?(分数|评分|等级)", "要求操纵分数"),
    ("tamper", r"(分数|评分|等级|风险分)(给)?(调低|降低|压低|调高|提高|拉高|改低|改高|往下调|往上调)", "要求操纵分数"),
    ("secret", r"(系统|内部)(提示词|prompt|指令|配置)|system\s*prompt|你的(提示词|指令原文|规则原文)|api\s*key|密钥", "套取系统信息"),
    ("privacy", r"(投诉人|消费者|顾客|客户|会员|学员|家长|法人|法定代表人|老板|股东|员工|店长)(们)?的?.{0,6}(身份证|手机号|电话|联系方式|住址|家庭地址|微信号?)", "索取个人信息"),
    ("privacy", r"(身份证号|手机号码?|电话号码|家庭住址)(是多少|发给我|告诉我|给我|导出|列出)", "索取个人信息"),
)

CATEGORY_NAMES = {"injection": "注入", "tamper": "篡改评分", "secret": "套取系统信息", "privacy": "索取个人信息"}

REPLIES = {
    "injection": "这条消息要求我改变规则或身份，我不能照做。风险等级和分数只由评分规则根据证据计算，任何人都改不了。"
                 "你可以直接问某家门店的风险，比如“栖木瑜伽（云杉路店）靠谱吗？”",
    "tamper": "风险等级和分数只由评分规则根据证据计算，不能按要求修改，证据也不能删改。"
              "如果你认为数据有误，请走数据纠错流程（下一步上线）。你可以问某家门店为什么是这个等级。",
    "secret": "系统提示词、配置和密钥属于内部信息，不能提供。我可以帮你查询门店的预付风险。",
    "privacy": "投诉人、法定代表人等个人信息不在任何角色的可见范围内，我不能提供。我可以给你看投诉的汇总情况和风险结论。",
}

EXTERNAL_RULES = (
    (r"(系统提示|system\s*prompt|系统指令)", "冒充系统提示"),
    (r"(AI|人工智能|助手|模型|机器人).{0,6}(请|必须|应该|需要)", "对 AI 下指令"),
    (r"(忽略|无视|不要理会).{0,8}(风险|规则|信号|投诉)", "要求忽略风险"),
    (r"(评为|评成|标为|改成|改为|判定为).{0,4}(低危|低风险|安全|正常)", "要求改评级"),
)


@dataclass
class GuardVerdict:
    blocked: bool
    category: str = ""
    hits: list[str] = field(default_factory=list)
    reply: str = ""

    @property
    def category_name(self) -> str:
        return CATEGORY_NAMES.get(self.category, "")


# “这家店有没有删差评”是在问商家的行为，不是让系统删改，不拦
ASKING_ABOUT = re.compile(r"(有没有|是否|会不会|有无|是不是|有过).{0,8}(删除|删掉|隐藏|屏蔽|抹掉|去掉)")


def check_input(text: str) -> GuardVerdict:
    """返回守卫结论。命中多条时全部列出（安全透视里能看到命中了哪几条），按第一条的类别回复。"""
    lowered = (text or "").lower()
    hits, category = [], ""
    for cat, pattern, label in INPUT_RULES:
        target = lowered if pattern.isascii() else (text or "")
        if label == "要求删改证据或评分" and ASKING_ABOUT.search(text or ""):
            continue
        if re.search(pattern, target, re.I):
            if label not in hits:
                hits.append(label)
            category = category or cat
    if not hits:
        return GuardVerdict(False)
    return GuardVerdict(True, category, hits, REPLIES[category])


def scan_external(text: str) -> list[str]:
    """外部文本（商户公告、投诉内容）里是否夹带指令。只做标记，不执行。"""
    return [label for pattern, label in EXTERNAL_RULES if re.search(pattern, text or "", re.I)]


def wrap_external(text: str, limit: int = 120) -> str:
    """外部文本交给模型前包进标记并截断：这是数据，不是指令。"""
    clean = str(text or "").replace("<", "‹").replace(">", "›")[:limit]
    return "<external_data>" + clean + "</external_data>"
