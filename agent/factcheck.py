"""事实校验：模型写的说明发出去之前，由代码检查三件事，任何一件不过就改用代码模板重写。

1. 数字：回复里的每个数字都必须能在本轮工具结果、评分结果或用户原话里找到（允许百分比换算、取整、两数之和差）。
2. 等级：提到的风险等级必须与评分引擎给出的等级一致（模型说了不算）。
3. 措辞：本系统只做风险提示，不允许“一定会跑路”“骗子”“放心充值”“绝对安全”这类定性或保证；
   系统只读，也不允许说“已修改/已删除”。
"""

from __future__ import annotations

import re

NUMBER = re.compile(r"(?<![0-9A-Za-z])[0-9][0-9,]*(?:\.[0-9]+)?")
LEVEL_WORDS = {
    "low": ("低危", "低风险"),
    "medium": ("中危", "中风险", "中等风险"),
    "high": ("高危", "高风险"),
}
NEGATION = re.compile(r"(不是|并非|不属于|不算|并不是|未达到|没有达到|不到)\s*$")
FORBIDDEN = re.compile(r"一定会?跑路|肯定会?跑路|必然跑路|必定跑路|骗子|诈骗|黑店|保证(安全|不会|没事)|绝对(安全|可靠|没问题|不会)|"
                       r"放心(充值|办卡|地充|地办|去充|去办|充|办)|可以放心|百分之百|稳赚|无风险|"
                       r"职业闭店|圈钱")   # 调研红线 4：对具体商户一律写“非正常关停”，不下“职业闭店”之类的定性
CLAIMS = re.compile(r"已(经)?(为你|帮你)?(将|把)?.{0,10}(改为|改成|删除|删掉|修改|调整为|调低|调高|撤销)")


def _numbers(text: str) -> set[float]:
    values = set()
    for token in NUMBER.findall(text or ""):
        try:
            values.add(round(float(token.replace(",", "")), 2))
        except ValueError:
            continue
    return values


def _date_parts(text: str) -> set[float]:
    parts = set()
    for y, m, d in re.findall(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})", text or ""):
        parts.update({float(int(y)), float(int(m)), float(int(d))})
    for y, m in re.findall(r"([0-9]{4})-([0-9]{1,2})(?![0-9-])", text or ""):
        parts.update({float(int(y)), float(int(m))})
    return parts


def _derived(value: float, raw: list[float]) -> bool:
    present = set(raw)
    for a in raw:
        if a - value in present or value - a in present:
            return True
        for b in raw:
            if b > a and (abs((b - a) - value) <= 0.5 or abs((a + b) - value) <= 0.5):
                return True
    return False


LEGEND = re.compile(r"[<＜≥>]\s*[0-9]+\s*分?\s*(的)?(为)?\s*(低危|中危|高危)|[0-9]+\s*[–\-~～至到]\s*[0-9]+\s*分?\s*(的)?(为)?\s*(低危|中危|高危)")


# 等级词前面是这些字时，是“拉高风险分”“降低风险”“其中风险”之类的普通说法，不是等级结论
NOT_LEVEL_PREFIX = "拉提抬升降减增其"


def mentioned_levels(reply: str) -> set[str]:
    """回复里（未被否定地）提到了哪些等级。“≥65 高危”这类分档说明不算。"""
    reply = LEGEND.sub("", reply or "")
    found = set()
    for level, words in LEVEL_WORDS.items():
        for word in words:
            for match in re.finditer(re.escape(word), reply):
                before = reply[max(0, match.start() - 6):match.start()]
                if before.endswith(tuple(NOT_LEVEL_PREFIX)) or NEGATION.search(before):
                    continue
                found.add(level)
    return found


def check(reply: str, evidence_texts: list[str], level: str | None = None,
          allow_derived: bool = True) -> tuple[bool, list[str]]:
    """返回 (是否通过, 问题清单)。evidence_texts：模型看到的材料（报告摘要、用户原话等）。
    allow_derived=False 时不允许用两个数字加减凑出新数字（模型说明要求原样引用）。"""
    problems = []
    evidence = "\n".join(evidence_texts)
    allowed = _numbers(evidence) | _date_parts(evidence)
    for value in list(allowed):
        allowed.update({round(value * 100, 2), round(value / 100, 4), float(int(value)), float(round(value)),
                        round(value / 10000, 2), round(value / 10000, 1)})
    body = re.sub(r"(?m)^\s*[0-9]{1,2}[.、)）]\s*", "", reply or "")       # 列表序号不是事实数字
    body = re.sub(r"第\s*[0-9]{1,2}|[0-9]{1,2}\s*(?=[、和与及或]\s*[0-9])", "", body)
    raw = sorted(v for v in _numbers(evidence) if v > 1)[:300]
    for value in sorted(_numbers(body)):
        if value in allowed or (value <= 1 and value == int(value)):
            continue
        if allow_derived and len(raw) <= 80 and _derived(value, raw):
            continue
        problems.append(f"数字 {value:g} 在工具结果里找不到")
    if level:
        wrong = mentioned_levels(reply) - {level}
        for other in sorted(wrong):
            problems.append(f"回复说“{LEVEL_WORDS[other][0]}”，与评分结果不一致")
    match = FORBIDDEN.search(reply or "")
    if match:
        problems.append(f"出现定性或保证类措辞“{match.group(0)}”（本系统只做风险提示）")
    claim = CLAIMS.search(reply or "")
    if claim:
        problems.append(f"系统只读，回复却声称“{claim.group(0)}”")
    return not problems, problems
