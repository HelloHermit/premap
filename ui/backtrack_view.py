"""证据回溯：一家店完整的商户侧证据链（主体层 / 司法层 / 门店层 / 关联层），本人手里的证据，维权需要的证明去哪儿找。

数据全部来自 adapters.views.evidence_chain（团队权限 rights.generate＋储值关系约束放行后，用团队工具取证）。
这里只负责展示和导出 Markdown 清单。对具体商户只写事实和“非正常关停”，不下定性结论。
"""

from __future__ import annotations

import html
from datetime import date

import streamlit as st

from adapters.contracts import Backtrack
from adapters.registry import ROLE_NAMES, TABLE_NAMES
from adapters.views import RIGHTS_QUERY

from .style import md_escape, sim_tag
from .texts import CONSUMER_EVIDENCE, DISCLAIMER, LEVEL_STYLE, RIGHTS_GUIDE

CLOSED = {"注销": "主体已经注销", "吊销": "营业执照已被吊销"}


def card_months(card: dict) -> int | None:
    """储值卡的期限（月）：到期日 − 办卡日。"""
    try:
        start, end = date.fromisoformat(card["buy_date"]), date.fromisoformat(card["expire_date"])
    except (KeyError, ValueError):
        return None
    return (end.year - start.year) * 12 + (end.month - start.month)


def card_line(card: dict) -> str:
    months = card_months(card)
    term = f"（约 {months} 个月）" if months is not None else ""
    return (f"储值卡 {card['card_id']}：充值 {card['amount']} 元，{card['buy_date']} 办卡、{card['expire_date']} 到期{term}，"
            f"余额 {card['balance']} 元")


def render_backtrack(result: Backtrack) -> None:
    report = result.report
    st.markdown(f"### {html.escape(report.name)} {sim_tag()}", unsafe_allow_html=True)
    st.caption(f"{report.district} · {report.category} · 商户编号 {report.merchant_id} · {result.generated_at} 由"
               f"{ROLE_NAMES.get(result.role, result.role)}调取")
    level_name, level_color, level_icon = LEVEL_STYLE[report.level]
    row = st.container(horizontal=True)
    row.badge(f"工商登记：{report.status}", color="red" if report.status in CLOSED else "gray")
    row.badge(f"团队评分 {report.score} 分 · {level_name}", icon=level_icon, color=level_color)
    if report.status in CLOSED:
        st.warning(f"这家店的工商登记状态是“{report.status}”：{CLOSED[report.status]}。维权时把公示页面截图保存好，留下日期。",
                   icon=":material/gavel:")
    for note in report.notes:
        st.warning(note, icon=":material/info:")

    st.markdown("**团队 Agent 的维权建议**")
    st.info(result.team_advice or "团队 Agent 这次没有给出维权建议。", icon=":material/support_agent:")
    st.caption(f"以“{RIGHTS_QUERY}”问团队 Agent 得到（维权意图，团队固定回答）。")

    st.markdown("**商户侧证据链**　团队只读工具取到的证据，按“是谁的事”分四层；每条都带来源编号。")
    for layer in result.layers:
        with st.container(border=True):
            st.markdown(f"**{layer['layer']}**　{layer['desc']}")
            for item in layer["items"]:
                mark = "✓" if item["ok"] else "✗ 取不到"
                where = f"来源编号 {item['source_id']} · " if item["source_id"] else ""
                st.caption(f"{mark}　{item['label']}（{item['tool']}）· {where}来源表 {TABLE_NAMES.get(item['table'], item['table'])}")
                st.markdown("\n".join(f"- {md_escape(line)}" for line in item["lines"]))
                if item["records"]:
                    with st.expander(f"原始记录（{len(item['records'])} 条）"):
                        st.dataframe(item["records"], hide_index=True, width="stretch")
                elif item["record_ids"]:
                    shown = "、".join(item["record_ids"][:8]) + (f" 等 {len(item['record_ids'])} 条" if len(item["record_ids"]) > 8 else "")
                    st.caption(f"记录编号：{shown}")
    if not result.full_profile:
        st.caption("原始记录需要“查看完整证据”权限（分析师、管理员）；按下面的指引，你可以自己到公开渠道取证。")

    st.markdown("**你手里的证据（消费者侧）**")
    if result.cards:
        for card in result.cards:
            st.markdown(f"- {md_escape(card_line(card))}（团队储值卡表 prepaid_cards）")
    else:
        st.caption("团队储值卡表里没有你在这家店的卡（演示里的储值关系是在左侧手动指定的）。")
    st.markdown("\n".join(f"- {md_escape(x)}" for x in CONSUMER_EVIDENCE))

    st.markdown("**维权需要的证明去哪儿找**")
    st.dataframe([{"层": layer, "去哪儿找": where, "找什么": what} for layer, where, what in RIGHTS_GUIDE],
                 hide_index=True, width="stretch")
    st.download_button("下载证据清单（Markdown）", data=backtrack_markdown(result).encode("utf-8"),
                       file_name=f"证据清单_{report.merchant_id}_仿真数据.md", mime="text/markdown", icon=":material/download:")
    st.caption("本次调取已写入团队审计日志（意图 rights_backtrack）。对具体商户，本系统只写事实和“非正常关停”，不下定性结论。")


def backtrack_markdown(result: Backtrack) -> str:
    """可下载的证据清单：只含来源编号、事实和取证指引；不含暴雷标签、不含任何联系方式。"""
    r = result.report
    lines = [f"# 证据清单：{r.name}（仿真数据）", "",
             f"- 商户编号：{r.merchant_id}；所在区：{r.district}；业态：{r.category}；工商登记状态：{r.status}",
             f"- 团队评分引擎：{r.score} 分，{LEVEL_STYLE[r.level][0]}",
             f"- 生成时间：{result.generated_at}；调取角色：{ROLE_NAMES.get(result.role, result.role)}", "",
             f"> {DISCLAIMER}", "", "## 团队 Agent 的维权建议", "", result.team_advice or "（无）", "", "## 商户侧证据链", ""]
    for layer in result.layers:
        lines += [f"### {layer['layer']}：{layer['desc']}", ""]
        for item in layer["items"]:
            head = f"- {item['label']}（{item['tool']}" + (f"，来源编号 {item['source_id']}" if item["source_id"] else "") + \
                f"，来源表 {item['table']}）：" + "；".join(item["lines"])
            lines.append(head)
            if item["record_ids"]:
                lines.append(f"  - 记录编号：{'、'.join(item['record_ids'])}")
        lines.append("")
    lines += ["## 本人手里的证据", ""]
    lines += [f"- {card_line(c)}" for c in result.cards] or ["- 团队储值卡表里没有本人在这家店的卡"]
    lines += [f"- 请准备：{x}" for x in CONSUMER_EVIDENCE]
    lines += ["", "## 维权需要的证明去哪儿找", ""]
    lines += [f"- {layer}：{where}——{what}" for layer, where, what in RIGHTS_GUIDE]
    return "\n".join(lines) + "\n"
