"""红线检查：表里不许出现个人信息和网址；封存前的脱敏版还不许出现店名、信用代码、案号、决定书号。

对应《调研视察任务安排 v7》第九节：
  红线 2 不碰个人信息——不记身份证、手机号、住址、投诉人……电话只记“是否相同（是/否）”；
  红线 5 不外传——封存前店名换编号；URL 只存加密原件；
  清理分层——店名、案号、决定书号、URL 属于可识别信息。
报告里只给打码后的片段，原文不落进任何输出文件。
"""

from __future__ import annotations

import re

# 任何时候都不许出现（采集表、合并表、脱敏版都一样）
PERSONAL = (
    ("身份证号", re.compile(r"(?<![0-9A-Za-z])[1-9]\d{5}(?:18|19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![0-9A-Za-z])")),
    ("手机号", re.compile(r"(?<!\d)1[3-9]\d(?:[\s-]?\d{4}){2}(?!\d)")),
    ("固定电话", re.compile(r"(?<!\d)0\d{2,3}[\s-]?\d{7,8}(?!\d)")),
    ("邮箱", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("银行卡号", re.compile(r"(?<!\d)\d{16,19}(?!\d)")),
    ("微信号/QQ", re.compile(r"(?:微信号?|vx|VX|QQ|qq)\s*[:：]?\s*[A-Za-z0-9_-]{5,20}")),
    ("网址", re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|cn|net|org)(?:/\S*)?\b", re.IGNORECASE)),
)

# 脱敏版另外不许出现（原始合并表里可以有，用来核对）
IDENTIFYING = (
    ("案号/决定书号", re.compile(r"[（(〔\[]\s*\d{4}\s*[）)〕\]][^，,。；;\s]{0,20}?\d+\s*号")),
    ("信用代码", re.compile(r"(?<![0-9A-Z])[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-Z])")),
)


def mask(value: str) -> str:
    """只留头 2 位和尾 2 位：13800001234 → 13*******34。"""
    value = str(value)
    if len(value) <= 4:
        return "*" * len(value)
    return value[:2] + "*" * (len(value) - 4) + value[-2:]


def personal_hits(text: str, skip: tuple = ()) -> list[tuple[str, str]]:
    """返回 [(类型, 打码片段)]。skip 里的类型不查（例如 P1 本身就是 18 位代码，不按身份证/银行卡查）。"""
    hits, taken = [], []
    for kind, pattern in PERSONAL:
        if kind in skip:
            continue
        for match in pattern.finditer(text or ""):
            span = match.span()
            if any(a <= span[0] < b or a < span[1] <= b for a, b in taken):
                continue  # 同一段数字只报一次（身份证不再算银行卡）
            taken.append(span)
            hits.append((kind, mask(match.group(0))))
    return hits


def redact(text: str, skip: tuple = ()) -> str:
    """输出前打码：个人信息即使混进了原表，也不会被复制到合并表、冲突清单和报告里。"""
    for kind, pattern in PERSONAL:
        if kind not in skip:
            text = pattern.sub(lambda m: mask(m.group(0)), text or "")
    return text or ""


def identifying_hits(text: str, names: tuple = ()) -> list[tuple[str, str]]:
    """脱敏版检查：案号、信用代码、已知店名。"""
    hits = [(kind, mask(m.group(0))) for kind, pattern in IDENTIFYING for m in pattern.finditer(text or "")]
    hits += [("店名/企业名", mask(name)) for name in names if name and name in (text or "")]
    return hits


def scrub(text: str, names: dict) -> tuple[str, list[str]]:
    """脱敏：已知店名换成编号，案号、信用代码换成占位。names: {名称: 编号}。返回（新文本，替换了什么）。"""
    done = []
    for name in sorted(names, key=len, reverse=True):
        if name and name in text:
            text = text.replace(name, names[name])
            done.append("店名→编号")
    for kind, pattern in IDENTIFYING:
        text, count = pattern.subn(f"（{kind.split('/')[0]}已脱敏）", text)
        done += [kind] * count
    return text, done
