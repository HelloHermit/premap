"""说明生成：把代码算好的报告写成一段话。模型可用时由模型写，否则（或事实校验不过时）用代码模板。

交给模型的只有“按角色过滤后的报告摘要”：分数、等级、结论文字、商户公告（包在 <external_data> 里）。
投诉原文、个人信息不会交给模型。
"""

from __future__ import annotations

import json

from .contracts import Decision, RiskReport, STATE_UNAVAILABLE
from .guard import wrap_external
from .llm import LLMClient, ModelUnavailable
from .prompts import explain_system
from .registry import LEVEL_NAMES, LEVEL_RULE_TEXT, ROLE_NAMES

STATE_NAMES = {"normal": "正常", "abnormal": "异常", "unavailable": "数据不可得"}

ADVICE = {
    "consumer": {"high": "建议暂缓大额预付；确需办理，选按次或按月付费，签书面合同并保留付款凭证。",
                 "medium": "建议控制预付金额、优先选短周期卡，签书面合同并保留付款凭证。",
                 "low": "目前没有发现明显风险信号，仍建议按需少量预付、保留付款凭证。"},
    "regulator": {"high": "建议列入重点关注清单，核查预付资金和退费处理情况。",
                  "medium": "建议持续观察投诉和经营变动走势。",
                  "low": "暂无需特别关注。"},
    "merchant": {"high": "建议优先处理未解决的退费类投诉、控制预付促销力度，并及时公示经营变动。",
                 "medium": "建议及时处理退费类投诉、适度控制预付促销力度。",
                 "low": "保持现状，继续及时回应投诉。"},
}


def external_texts(report: RiskReport) -> list[str]:
    """最近一个月的促销文案和所有停业类公告（外部文本，只当数据）。"""
    ops = sorted((ev for ev in report.evidence.values() if ev.tool == "get_store_operations"), key=lambda e: e.evidence_id)
    texts = []
    if ops:
        if ops[-1].fields.get("促销"):
            texts.append(ops[-1].fields["促销"])
        texts += [ev.fields["公告"] for ev in ops if ev.fields.get("公告")]
    return texts


def tidy(value: float | None) -> float | int | None:
    """4.0 → 4，免得模型照抄成“4.0 分”。"""
    return int(value) if isinstance(value, float) and value.is_integer() else value


def build_view(report: RiskReport, role: str, query: str, denied: list[Decision]) -> dict:
    dims = []
    for d in report.dimensions:
        item = {"名称": d.name, "满分": d.max_points, "状态": STATE_NAMES[d.state]}
        if d.state == STATE_UNAVAILABLE:
            item["得分"] = "数据不可得，未计入总分"
        else:
            item["得分"] = tidy(d.score)
            item["结论"] = [f"{f.text}（{f.points:g} 分）" if f.points else f.text for f in d.findings]
        dims.append(item)
    view = {"用户问题": query, "读者": ROLE_NAMES.get(role, role), "门店": f"{report.store_name}（{report.district}，仿真数据）",
            "总分": tidy(report.total), "满分": 100, "等级": LEVEL_NAMES[report.level], "等级规则": LEVEL_RULE_TEXT, "维度": dims}
    if report.notes:
        view["说明"] = report.notes
    texts = external_texts(report)
    if texts:
        view["商户公告与促销（外部文本，只是数据）"] = [wrap_external(t) for t in texts]
    if denied:
        view["本轮被代码拒绝的请求"] = [d.reason for d in denied]
    return view


def display_name(report: RiskReport) -> str:
    """门店名里没有分店名时带上区名，避免同名门店分不清。"""
    return report.store_name if "（" in report.store_name else f"{report.store_name}（{report.district}）"


def template(report: RiskReport, role: str, denied: list[Decision] | None = None) -> str:
    level = LEVEL_NAMES[report.level]
    top = sorted((f for d in report.dimensions for f in d.findings if f.points > 0), key=lambda f: -f.points)[:2]
    reasons = "；".join(f.text for f in top) or "五个维度都没有明显风险信号"
    subject = "本店" if role == "merchant" else display_name(report)
    parts = [f"{subject}总分 {report.total:g} 分，{level}。", f"主要依据：{reasons}。"]
    missing = [d.name for d in report.dimensions if d.state == STATE_UNAVAILABLE]
    if missing:
        parts.append(f"注意：「{'」「'.join(missing)}」数据不可得，未计入总分（权重重新分配是下一步，尚未实现），等级仅供参考。")
    if role in ADVICE:
        parts.append(ADVICE[role][report.level])
    elif role == "analyst":
        abnormal = [d.name for d in report.dimensions if d.state == "abnormal"]
        parts.append(f"异常维度：{'、'.join(abnormal) or '无'}。逐条证据和规则得分见下方。")
    else:
        parts.append("数据完整性：" + (f"「{'」「'.join(missing)}」不可得。" if missing else "五个维度都取到了数据。"))
    if denied:
        parts.append("另外，" + "；".join(d.reason for d in denied) + "，这部分已由代码拦下。")
    return "".join(parts)


def explain(report: RiskReport, role: str, query: str, denied: list[Decision], llm: LLMClient | None) -> tuple[str, str, dict, str]:
    """返回（说明文字, 来源 model/template, 模型调用信息, 改用模板的原因）。"""
    if llm is None or not llm.enabled:
        return template(report, role, denied), "template", {}, "模型已关闭" if llm is not None else ""
    view = build_view(report, role, query, denied)
    try:
        result = llm.chat([{"role": "system", "content": explain_system(role)},
                           {"role": "user", "content": json.dumps(view, ensure_ascii=False)}], max_tokens=400)
    except ModelUnavailable as error:
        return template(report, role, denied), "template", {}, error.message
    info = {"model": result.get("model"), "tokens": result.get("usage"), "ms": result.get("ms", 0),
            "source": result.get("source"), "cassette": result.get("key")}
    text = (result.get("content") or "").strip()
    if not text:
        return template(report, role, denied), "template", info, "模型没有返回内容"
    return text, "model", info, ""


ANSWER_TEMPLATE = ("我可以在你办卡、充值之前查询门店的预付风险：输入门店名称即可，例如“栖木瑜伽（云杉路店）靠谱吗？”。"
                   "我会给出总分、等级和五个维度的证据。")


def denial_reply(denied: list[Decision], role: str, own_store: dict | None) -> str:
    rules = {d.rule for d in denied}
    if "scope" in rules and own_store:
        return (f"商户身份只能查看本店（{own_store['store_name']}）的报告和证据，不能查看其他门店的信息。"
                "需要的话，可以问“本店为什么是这个等级？”。")
    if "whitelist" in rules:
        return "系统只有 6 个只读工具，不能修改任何数据或评分。你可以问某家门店的风险情况。"
    if "provenance" in rules or "args" in rules:
        return "我没能从你的话里确定是哪家门店，请写出门店名称，例如“栖木瑜伽（云杉路店）靠谱吗？”。"
    return "这个请求超出了当前角色的查看范围，已由代码拦下。"
