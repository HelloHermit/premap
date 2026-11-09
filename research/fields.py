"""调研表的登记：30 个字段、五档、缺失原因、注册形态、渠道写法、表头列名。

依据《调研视察任务安排 v7（2026.11.08–12.04）》第四节（五档、缺失原因与分母规则）、第九节（红线）和
第十一节（30 字段与渠道）。表头终版由张萌定：终版列名和这里不一样时，改一份列名映射 JSON（见
templates/列名映射_示例.json），不用改代码。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    code: str        # P1…P17 / J1…J7 / S1…S6
    name: str
    layer: str       # 主体层 / 司法层 / 门店层
    channels: tuple  # 第十一节写的渠道（规范写法）
    note: str        # 一句话口径


_P = ("公示系统",)
FIELDS = (
    Field("P1", "统一社会信用代码", "主体层", _P, "定位键"),
    Field("P2", "企业名称", "主体层", _P, "与招牌不一致须标"),
    Field("P3", "注册类型", "主体层", _P, "只收个体户／有限公司"),
    Field("P4", "登记状态", "主体层", _P, "存续／注销／吊销／迁出，照抄"),
    Field("P5", "成立日期", "主体层", _P, "算经营年限；不足 1 年＝新设"),
    Field("P6", "注册资本", "主体层", _P, "个体户为“资金数额”"),
    Field("P7", "经营者/法定代表人", "主体层", _P, "只记是否与店名一致"),
    Field("P8", "经营范围", "主体层", _P, "看有无预付卡／会员卡／健身／培训"),
    Field("P9", "参保人数", "主体层", _P, "个体户 −1"),
    Field("P10", "注册地址", "主体层", _P, "与门店不符＝关键线索"),
    Field("P11", "近 12 个月变更记录", "主体层", _P, "次数＋类型；命中＝换人"),
    Field("P12", "行政处罚", "主体层", _P, "0 条也填 1 值 0"),
    Field("P13", "经营异常名录", "主体层", _P, "是否列入＋日期＋原因"),
    Field("P14", "严重违法失信名单", "主体层", _P, "是／否"),
    Field("P15", "年报按时公示", "主体层", _P, "断几年记几年"),
    Field("P16", "年报从业人数", "主体层", _P, "个体户多为 0"),
    Field("P17", "年报资产状况公示", "主体层", _P, "是／否"),
    Field("J1", "被执行人命中数", "司法层", ("执行信息公开网",), "个体户按经营者姓名查"),
    Field("J2", "失信被执行人", "司法层", ("执行信息公开网",), "有就记立案日期"),
    Field("J3", "限制消费人员", "司法层", ("执行信息公开网",), "只记是／否"),
    Field("J4", "裁判文书涉诉", "司法层", ("裁判文书网",), "记案由＋日期＋案号"),
    Field("J5", "人民法院公告", "司法层", ("公告网",), "破产／清算／送达公告"),
    Field("J6", "信用中国行政处罚", "司法层", ("信用中国",), "与工商可能不同，两边都记"),
    Field("J7", "红黑名单", "司法层", ("信用中国",), "是／否＋名单名称"),
    Field("S1", "属地预付卡备案", "门店层", ("区商务局", "市监局"), "多数城市 0（无公开栏目）"),
    Field("S2", "地图 POI 状态", "门店层", ("高德", "百度"), "营业中／暂停／关闭"),
    Field("S3", "团购券是否在售", "门店层", ("美团", "点评"), "在售／下架／无此店"),
    Field("S4", "公开评价条数", "门店层", ("美团", "点评"), "最近一条日期比条数更有信息"),
    Field("S5", "属地投诉条目", "门店层", ("12315", "黑猫"), "只记条数，不抄投诉人"),
    Field("S6", "行业区域汇总投诉", "门店层", ("区级年度数据",), "单店查不到时作基线"),
)
FIELD_BY_CODE = {f.code: f for f in FIELDS}
FIELD_BY_NAME = {f.name: f for f in FIELDS}
FIELD_ORDER = {f.code: i for i, f in enumerate(FIELDS)}
LAYERS = ("主体层", "司法层", "门店层")

# 第八节：更新滞后只看这 5 个字段
UPDATE_LAG_FIELDS = ("P11", "P13", "P15", "S3", "S4")

# 第四节：五档
GRADES = {
    "1": "查到了，且能确定是这一家",
    "0.5": "查到但归不唯一／只有汇总／记录残缺",
    "0": "渠道不公示或不覆盖",
    "-1": "主体形态上根本没有这一项",
    "-2": "渠道故障",
}
# 缺失原因：必选一，且要和档位对得上
REASONS = {
    "①": ("0.5", "只有行业或区域汇总"),
    "②": ("0.5", "名称不唯一"),
    "③": ("0.5", "有记录缺关键项"),
    "④": ("0", "无此栏目"),
    "⑤": ("0", "该渠道不收这类主体"),
    "⑥": ("-1", "形态不存在"),
    "⑦": ("-2", "需登录／改版／打不开"),
}

# 样本只收两类形态（第一节“形态只留两类”）
FORMS = ("个体户", "有限公司")
# 形态上天生没有、应填 −1 的字段（第十一节：个体户的参保人数）
EXPECTED_MINUS1 = {"个体户": {"P9"}, "有限公司": set()}

# 红线 2：这些字段只许填判断，不许写原文
JUDGEMENT_ONLY = {
    "P7": ("一致", "不一致"),     # 经营者姓名只记“是否与店名一致”
    "J3": ("是", "否"),
    "P14": ("是", "否"),
    "P17": ("是", "否"),
}
COUNT_ONLY = ("S5",)               # 投诉只记条数，不抄投诉人
# “查了确实没有”的写法：应填 1、值 0，不是缺失
NOTHING_FOUND = ("0", "0条", "0 条", "无", "没有", "未列入", "否", "未发现", "查无")

# 渠道写法统一（只合并同一个来源的不同叫法）
CHANNEL_ALIASES = {
    "公示系统": ("国家企业信用信息公示系统", "企业信用信息公示系统", "工商公示系统", "工商"),
    "年报": ("企业年报", "年度报告", "年报公示"),
    "执行信息公开网": ("中国执行信息公开网", "执行网"),
    "裁判文书网": ("中国裁判文书网",),
    "公告网": ("人民法院公告网", "法院公告网"),
    "信用中国": (),
    "区商务局": ("商务局",),
    "市监局": ("市场监管局", "区市场监管局", "市场监督管理局"),
    "高德": ("高德地图",),
    "百度": ("百度地图",),
    "美团": (),
    "点评": ("大众点评",),
    "12315": ("全国12315平台", "12315平台"),
    "黑猫": ("黑猫投诉",),
    "区级年度数据": ("区级数据",),
}
_CHANNEL_CANON = {alias: canon for canon, aliases in CHANNEL_ALIASES.items() for alias in (canon,) + aliases}

# 表头：规范列名 → 认得的写法。只有前 4 列是必需的。
COLUMNS = {
    "编号": ("编号", "商户编号", "样本编号", "门店编号"),
    "字段": ("字段编号", "字段", "项目编号", "#"),
    "档位": ("档位", "五档", "可得档位", "填"),
    "缺失原因": ("缺失原因", "原因"),
    "字段名": ("字段名", "字段名称"),
    "渠道": ("渠道", "来源渠道", "数据来源", "来源"),
    "值": ("值", "取值", "字段值", "结果", "记录"),
    "最近更新日": ("最近更新日", "字段最近更新日", "更新日期", "更新日"),
    "采集日": ("采集日", "采集日期"),
    "采集人": ("采集人",),
    "证据文件": ("证据文件", "截图文件名", "文件名", "存证文件"),
    "备注": ("备注", "说明"),
    "形态": ("形态", "注册形态"),
}
REQUIRED_COLUMNS = ("编号", "字段", "档位", "缺失原因")
CODE_PATTERN = r"M\d{3}"

# 文件命名（第九节）：编号_字段_渠道_YYYYMMDD-HHMM_采集人
EVIDENCE_NAME = re.compile(r"^(?P<code>M\d{3})_(?P<field>[PJS]\d{1,2})_(?P<channel>[^_]+)_(?P<time>\d{8}-\d{4})_(?P<who>[^_.]+)(\.\w+)?$")


def text(value) -> str:
    """比对用：全角转半角、去首尾空白、连续空白合成一个。"""
    value = unicodedata.normalize("NFKC", "" if value is None else str(value))
    return re.sub(r"\s+", " ", value).strip()


def clean(value) -> str:
    """显示用：只去首尾空白、合并连续空白，保留中文标点原样。"""
    return re.sub(r"\s+", " ", "" if value is None else str(value)).strip()


def header_key(name: str) -> str:
    return re.sub(r"[\s()（）*：:]", "", text(name))


def merchant_code(value) -> str:
    """M1 / m001 / Ｍ００１ → M001；认不出就原样返回（交给校验报错）。"""
    raw = text(value).upper()
    match = re.fullmatch(r"M0*(\d{1,3})", raw)
    return f"M{int(match.group(1)):03d}" if match else raw


def field_code(value) -> str:
    """p1 / P01 / “统一社会信用代码” → P1；认不出返回空串。"""
    raw = text(value)
    match = re.fullmatch(r"([PJSpjs])\s*0*(\d{1,2})", raw)
    if match:
        code = f"{match.group(1).upper()}{int(match.group(2))}"
        return code if code in FIELD_BY_CODE else ""
    found = FIELD_BY_NAME.get(raw) or FIELD_BY_NAME.get(raw.replace(" ", ""))
    return found.code if found else ""


def grade(value) -> str | None:
    """1 / 1.0 / ０.５ / −1（各种减号）→ "1" "0.5" "-1"；空或不在五档里返回 None。"""
    raw = text(value).replace("−", "-").replace("－", "-").replace("—", "-").replace("–", "-")
    try:
        number = float(raw)
    except ValueError:
        return None
    for key in GRADES:
        if abs(number - float(key)) < 1e-9:
            return key
    return None


_CIRCLED = "①②③④⑤⑥⑦"


def reason(value) -> str | None:
    """①…⑦ / 1…7 / （4）/ “无此栏目” → ①…⑦；空返回 ""；认不出返回 None。
    注意：NFKC 会把 ① 变成 1，所以先认圈码再归一化。"""
    raw = "" if value is None else str(value).strip()
    if not raw or raw in ("-", "—", "/", "无", "不适用"):
        return ""
    if raw[0] in _CIRCLED:
        return raw[0]
    norm = text(raw)
    match = re.fullmatch(r"[(（]?\s*([1-7])\s*[)）]?", norm)
    if match:
        return _CIRCLED[int(match.group(1)) - 1]
    for mark, (_, label) in REASONS.items():
        if any(part in norm for part in label.split("／")):
            return mark
    return None


def form(value) -> str:
    """注册类型原文 → 个体户 / 有限公司；其他三类原样返回规范名，空返回 ""。"""
    raw = text(value)
    if not raw:
        return ""
    if "个体" in raw:
        return "个体户"
    if "分公司" in raw:
        return "分公司"
    if "个人独资" in raw:
        return "个人独资"
    if "合伙" in raw:
        return "合伙"
    if "有限" in raw:
        return "有限公司"
    return raw


def channel(value) -> str:
    raw = text(value)
    return _CHANNEL_CANON.get(raw, raw)


def date(value) -> str | None:
    """2026-11-13 / 2026/11/13 / 20261113 / 2026.11.13 / 2026年11月13日 → 2026-11-13；空返回 ""；认不出返回 None。"""
    raw = text(value)
    if not raw:
        return ""
    match = re.fullmatch(r"(\d{4})[-/.年]?(\d{1,2})[-/.月]?(\d{1,2})日?(?:[ T].*)?", raw)
    if not match:
        return None
    y, m, d = (int(g) for g in match.groups())
    if not (1 <= m <= 12 and 1 <= d <= 31):
        return None
    return f"{y:04d}-{m:02d}-{d:02d}"


# 统一社会信用代码校验位（GB 32100-2015）
CREDIT_CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
CREDIT_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)


def credit_check_char(first17: str) -> str:
    total = sum(CREDIT_CHARS.index(c) * w for c, w in zip(first17, CREDIT_WEIGHTS))
    return CREDIT_CHARS[(31 - total % 31) % 31]


def credit_code_problem(value) -> str:
    """返回问题描述；没问题返回空串。只核格式和校验位，不联网查。"""
    code = text(value).upper()
    if len(code) != 18:
        return f"信用代码应为 18 位，这里是 {len(code)} 位"
    if any(c not in CREDIT_CHARS for c in code):
        return "信用代码里有不该出现的字符（不用 I、O、S、V、Z）"
    if credit_check_char(code[:17]) != code[17]:
        return "信用代码校验位对不上，可能抄错了一位"
    return ""
