"""风险报告：总分、等级、五个维度的分数与状态；每条结论（评分引擎给出的证据）都能展开看证据来源。

能看到多少由团队权限决定：有 risk.full_profile（分析师、监管人员、管理员）的角色能看原始记录；
消费者、商户只看结论、来源编号、来源表和记录编号。
"""

from __future__ import annotations

import html

import streamlit as st

from adapters.contracts import STATE_UNAVAILABLE, EvidenceItem, Report
from adapters.evidence import table_of, tool_label
from adapters.registry import DIM_SOURCES, LEVEL_RULE_TEXT, TABLE_NAMES, can_see_full_profile

from .style import sim_tag
from .texts import LEVEL_STYLE, STATE_STYLE

FACT_KEYS = {"business_lookup": "business", "risk_signals": "signals", "complaint_search": "complaints",
             "legal_check": "judicial", "graph_query": "graph", "store_lease": "store"}


def _fmt(value) -> str:
    return "—" if value is None else f"{value:g}"


def _score_card(report: Report) -> None:
    name, color, icon = LEVEL_STYLE[report.level]
    with st.container(border=True):
        left, right = st.columns([1, 2], gap="medium")
        with left:
            st.markdown(f'<div class="pm-score"><span class="pm-total">{report.score}</span>'
                        f'<span class="pm-of">/ 100 分</span></div>', unsafe_allow_html=True)
            st.badge(f"风险等级：{name}", icon=icon, color=color)
        with right:
            pos = max(0, min(100, report.score))
            st.markdown(
                f'<div class="pm-gauge" role="img" aria-label="总分 {report.score}，{name}">'
                f'<span class="pm-needle" style="left:{pos}%"></span></div>'
                '<div class="pm-gauge-legend"><span>0</span><span>35</span><span>65</span><span>100</span></div>',
                unsafe_allow_html=True)
            st.caption(f"分数越高风险越高：{LEVEL_RULE_TEXT}。分数和等级只由团队评分引擎 src/risk_engine.py 计算。")
    for note in report.notes:
        st.warning(note, icon=":material/info:")


def _dimension_overview(report: Report) -> None:
    st.markdown("**五个维度**")
    rows = []
    for d in report.dimensions:
        state, _, symbol = STATE_STYLE[d.state]
        width = 0 if d.score is None else d.score / d.max_points * 100
        css = {"normal": "ok", "abnormal": "bad", "unavailable": "off"}[d.state]
        rows.append(
            '<div style="display:grid;grid-template-columns:minmax(84px,7em) 1fr minmax(64px,5em) minmax(86px,7em);'
            'gap:8px;align-items:center;margin:4px 0;">'
            f'<span>{html.escape(d.name)}</span>'
            f'<div class="pm-bar {d.state}"><span style="width:{width:.0f}%"></span></div>'
            f'<span style="text-align:right">{_fmt(d.score)} / {d.max_points}</span>'
            f'<span class="pm-stage {css}" style="text-align:center">{symbol} {state}</span></div>')
    st.markdown("".join(rows), unsafe_allow_html=True)
    st.caption("维度状态是界面按团队引擎输出推导的：取不到数据记“数据不可得”；得分达到该维度满分的 40% 记“异常”；"
               "否则记“正常”。40% 这条线待张萌的评分表确认。")


def _evidence_body(item: EvidenceItem, full: bool) -> None:
    st.caption(f"来源编号 {item.source_id} · 取证工具：{tool_label(item.tool)}（{item.tool}）· "
               f"来源表：{TABLE_NAMES.get(item.table, item.table)}（{item.table}）· {len(item.record_ids)} 条记录")
    if full and item.records:
        st.dataframe(item.records, hide_index=True, width="stretch")
    elif item.record_ids:
        shown = "、".join(item.record_ids[:8]) + (f" 等 {len(item.record_ids)} 条" if len(item.record_ids) > 8 else "")
        st.caption(f"记录编号：{shown}")
        if not full:
            st.caption("原始记录需要“查看完整证据”权限（分析师、监管人员、管理员）。")


def _sources_checked(key: str, facts: dict) -> str:
    parts = []
    for source in DIM_SOURCES[key]:
        result = facts.get(FACT_KEYS[source]) or {}
        sid = result.get("source_id") or ("取不到" if result.get("ok") is False else "—")
        parts.append(f"{tool_label(source)} {sid}（{table_of(source)}）")
    return "；".join(parts)


def _dimension_details(report: Report, role: str) -> None:
    full = can_see_full_profile(role)
    for d in report.dimensions:
        state, color, _ = STATE_STYLE[d.state]
        with st.container(border=True):
            head = st.container(horizontal=True, vertical_alignment="center")
            head.markdown(f"**{d.name}**　{_fmt(d.score)} / {d.max_points} 分")
            head.badge(state, color=color)
            st.caption("已查数据：" + _sources_checked(d.key, report.facts))
            if d.state == STATE_UNAVAILABLE:
                st.info(f"数据不可得：{d.unavailable_reason}。团队引擎把这个维度按 {d.engine_score} 分计入了总分；"
                        "按设计应把它的权重重新分配给其他维度——这是下一步，目前尚未实现。", icon=":material/help:")
                continue
            if not d.evidence:
                st.caption("评分引擎没有为这个维度列出风险证据。")
            for item in d.evidence:
                with st.expander(f"结论：{item.text}"):
                    _evidence_body(item, full)


def _role_extras(report: Report, role: str) -> None:
    if role == "merchant":
        abnormal = [d.name for d in report.dimensions if d.state == "abnormal"]
        tips = {"投诉信号": "及时处理投诉，尤其是退款类，保留处理记录", "司法风险": "尽快履行生效裁判、处理合同纠纷",
                "经营稳定性": "法人、注册资本、社保人数变动后及时告知会员", "图谱关联": "说明与已暴雷关联方的关系，必要时公示",
                "门店经营面": "租约到期前公示续租或迁址安排，关注评分变化"}
        with st.container(border=True):
            st.markdown("**改进建议（商户自查）**")
            for name in abnormal or ["无"]:
                st.markdown(f"- {tips.get(name, '目前没有明显风险信号，保持及时回应投诉')}")
            st.button("申请数据纠错（下一步，尚未开放）", disabled=True, key="merchant_appeal")
    if role == "regulator":
        advice = {"高": "建议列入重点关注清单，核查预付资金和退款处理情况。", "中": "建议持续观察投诉和经营变动走势。",
                  "低": "暂无需特别关注。"}[report.level]
        st.info(f"监管提示：{advice}", icon=":material/policy:")


def render_report(report: Report, role: str) -> None:
    title = report.name if "（" in report.name else f"{report.name}（{report.district}）"
    st.markdown(f"### {html.escape(title)} {sim_tag()}", unsafe_allow_html=True)
    st.caption(f"{report.district} · {report.category} · 工商状态：{report.status} · 商户编号 {report.merchant_id}")
    _score_card(report)
    _dimension_overview(report)
    st.markdown("**结论与证据**　每条结论都是评分引擎给出的证据，点开能看到来源编号、取证工具、来源表和记录。")
    _dimension_details(report, role)
    _role_extras(report, role)
