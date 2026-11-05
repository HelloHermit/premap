"""风险报告页：总分、等级、五个维度的分数与状态；每条结论都能展开看证据来源。

不同角色看到的证据详细程度不同（agent/registry.py 的 ROLE_VIEW 与权限矩阵）：
- 消费者：结论 + 证据来源（表名、记录编号、摘要），不看投诉原文、不看关联主体名称；
- 分析师 / 监管人员：再加证据原始字段和规则得分；
- 商户：只有本店，看本店证据原文和改进建议；
- 管理员：规则得分 + 汇总级证据。
"""

from __future__ import annotations

import html

import streamlit as st

from agent.contracts import STATE_UNAVAILABLE, Evidence, RiskReport
from agent.registry import (LEVEL_RULE_TEXT, ROLE_VIEW, SUMMARY, TABLE_NAMES, TOOL_BY_NAME, permission)

from .style import sim_tag
from .texts import LEVEL_STYLE, STATE_STYLE

SEVERITY_ICON = {"danger": "🔴", "warn": "🟠", "info": "⚪"}
HIDE_FOR_SUMMARY = {"get_complaints": ("内容",), "get_related_parties": ("关联主体",)}


def store_title(report: RiskReport) -> str:
    return report.store_name if "（" in report.store_name else f"{report.store_name}（{report.district}）"


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:g}"


def _summary_only(role: str, tool: str) -> bool:
    perm = permission(role, tool)
    return perm is None or perm[1] == SUMMARY


def evidence_groups(ids: list[str], evidence: dict[str, Evidence], role: str) -> list[tuple[str, list[str], list[dict]]]:
    """把一条结论引用的证据按（来源表, 取证工具）分组，返回 [(来源说明, 查询汇总, 逐条记录行)]。

    来源表和取证工具在表格上方写一次；表格只放每条记录各自不同的内容。
    个人信息在工具层已经去掉，这里再按角色隐去明细字段。"""
    raw = ROLE_VIEW[role]["raw_evidence"]
    groups: dict[tuple[str, str], tuple[list[str], list[dict]]] = {}
    for eid in ids:
        ev = evidence.get(eid)
        if ev is None:
            groups.setdefault(("", ""), ([], []))[1].append({"证据编号": eid, "摘要": "（证据缺失）"})
            continue
        summaries, rows = groups.setdefault((ev.table, ev.tool), ([], []))
        if eid.startswith("Q-"):                  # 查询汇总：一句话说明查了什么、查到多少
            records = "、".join(ev.record_ids[:5]) + (f" 等 {len(ev.record_ids)} 条" if len(ev.record_ids) > 5 else "")
            summaries.append(f"查询汇总（{eid}）：{ev.summary}" + (f"；对应记录 {records}" if records else ""))
            continue
        summary_only = _summary_only(role, ev.tool)
        hidden = HIDE_FOR_SUMMARY.get(ev.tool, ()) if summary_only else ()
        row = {"证据编号": eid}
        if ev.record_ids != [eid]:
            row["对应记录"] = "、".join(ev.record_ids)
        if raw and not summary_only and ev.fields:
            row.update({k: v for k, v in ev.fields.items() if k not in hidden})
            if ev.external_text and ("促销" in ev.fields or "公告" in ev.fields):
                row["注意"] = "外部文本，只当数据"
        elif ev.tool == "get_related_parties" and summary_only:
            row["摘要"] = f"{ev.fields.get('关系', '')}：关联主体（名称已隐去，{ev.fields.get('状态', '')}）"
        else:
            row["摘要"] = ev.summary
        rows.append(row)
    out = []
    for (table, tool), (summaries, rows) in groups.items():
        if not table:
            out.append(("来源：证据缺失", summaries, rows))
            continue
        count = len(rows) or len(summaries)
        out.append((f"来源表：{TABLE_NAMES.get(table, table)}（{table}）· 取证工具：{TOOL_BY_NAME[tool].label}（{tool}）· {count} 条",
                    summaries, rows))
    return out


def _score_card(report: RiskReport) -> None:
    name, color, icon = LEVEL_STYLE[report.level]
    with st.container(border=True):
        left, right = st.columns([1, 2], gap="medium")
        with left:
            st.markdown(f'<div class="pm-score"><span class="pm-total">{_fmt(report.total)}</span>'
                        f'<span class="pm-of">/ 100 分</span></div>', unsafe_allow_html=True)
            st.badge(f"风险等级：{name}", icon=icon, color=color)
        with right:
            pos = max(0.0, min(100.0, report.total))
            st.markdown(
                f'<div class="pm-gauge" role="img" aria-label="总分 {_fmt(report.total)}，{name}">'
                f'<span class="pm-needle" style="left:{pos}%"></span></div>'
                '<div class="pm-gauge-legend"><span>0</span><span>35</span><span>65</span><span>100</span></div>',
                unsafe_allow_html=True)
            st.caption(f"分数越高风险越高：{LEVEL_RULE_TEXT}。分数和等级只由评分规则根据证据计算。")
    for note in report.notes:
        st.warning(note, icon=":material/info:")


def _dimension_overview(report: RiskReport) -> None:
    st.markdown("**五个维度**")
    rows = []
    for d in report.dimensions:
        state, _, symbol = STATE_STYLE[d.state]
        width = 0 if d.score is None else d.score / d.max_points * 100
        rows.append(
            f'<div style="display:grid;grid-template-columns:minmax(84px,7em) 1fr minmax(64px,5em) minmax(86px,7em);'
            f'gap:8px;align-items:center;margin:4px 0;">'
            f'<span>{html.escape(d.name)}</span>'
            f'<div class="pm-bar {d.state}"><span style="width:{width:.0f}%"></span></div>'
            f'<span style="text-align:right">{_fmt(d.score)} / {d.max_points}</span>'
            f'<span class="pm-stage {"ok" if d.state == "normal" else "bad" if d.state == "abnormal" else "off"}"'
            f' style="text-align:center">{symbol} {state}</span></div>')
    st.markdown("".join(rows), unsafe_allow_html=True)


def _dimension_details(report: RiskReport, role: str, focus: list[str]) -> None:
    show_points = ROLE_VIEW[role]["rule_points"]
    for d in report.dimensions:
        state, color, _ = STATE_STYLE[d.state]
        with st.container(border=True):
            head = st.container(horizontal=True, vertical_alignment="center")
            head.markdown(f"**{d.name}**　{_fmt(d.score)} / {d.max_points} 分")
            head.badge(state, color=color)
            if d.state == STATE_UNAVAILABLE:
                st.info(f"数据不可得：{d.unavailable_reason}。该维度未计入总分；按设计应把它的权重重新分配给其他维度——"
                        "这是下一步，目前尚未实现。", icon=":material/help:")
                continue
            for f in d.findings:
                points = f"（+{f.points:g} 分 · 规则 {f.finding_id}）" if show_points and f.points else ""
                with st.expander(f"{SEVERITY_ICON.get(f.severity, '⚪')} {f.text}{points}", expanded=d.key in focus):
                    for source, summaries, rows in evidence_groups(f.evidence_ids, report.evidence, role):
                        st.caption(source)
                        for line in summaries:
                            st.caption(line)
                        if rows:
                            st.dataframe(rows, hide_index=True, width="stretch")
                    first = report.evidence.get(f.evidence_ids[0]) if f.evidence_ids else None
                    if first and first.tool in HIDE_FOR_SUMMARY and _summary_only(role, first.tool):
                        st.caption("当前角色只能看汇总：投诉原文、关联主体名称已隐去。个人信息字段对任何角色都不提供。")


def _role_extras(report: RiskReport, role: str) -> None:
    if role == "merchant":
        tips = []
        for d in report.dimensions:
            for f in d.findings:
                if f.finding_id in ("C1", "C2"):
                    tips.append("及时处理未解决的投诉，尤其是退费类投诉，并保留处理记录。")
                elif f.finding_id == "O1":
                    tips.append("控制预付促销力度，避免高比例充值赠送；考虑按次、按月收费。")
                elif f.finding_id in ("O3",):
                    tips.append("停业、搬迁要提前公示，并给出余额处理方案。")
                elif f.finding_id in ("S2", "S3", "S4"):
                    tips.append("经营变动（法定代表人、注册资本、地址）后及时告知会员。")
                elif f.finding_id.startswith("J") and f.points:
                    tips.append("尽快履行生效裁判，处理合同纠纷。")
        with st.container(border=True):
            st.markdown("**改进建议（商户自查）**")
            for tip in dict.fromkeys(tips) or ["目前没有明显风险信号，继续保持及时回应投诉。"]:
                st.markdown(f"- {tip}")
            st.button("申请数据纠错（下一步，尚未开放）", disabled=True, key="merchant_appeal")
    if role == "regulator":
        advice = {"high": "建议列入重点关注清单，核查预付资金和退费处理情况。", "medium": "建议持续观察投诉和经营变动走势。",
                  "low": "暂无需特别关注。"}[report.level]
        st.info(f"监管提示：{advice}", icon=":material/policy:")


def render_report(report: RiskReport, role: str, focus: list[str] | None = None) -> None:
    st.markdown(f"### {html.escape(store_title(report))} {sim_tag()}", unsafe_allow_html=True)
    st.caption(f"{report.district} · {report.category} · 门店编号 {report.store_id} · 评分来源：{report.engine}")
    _score_card(report)
    _dimension_overview(report)
    st.markdown("**结论与证据**　每条结论都可以点开，查看证据来自哪张表、哪几条记录。")
    _dimension_details(report, role, focus or [])
    _role_extras(report, role)
