"""安全透视：把团队 Agent 一轮处理的每一步画出来。

上面一排是团队方案里的 10 个节点：输入守卫 → 越权意图 → 意图理解 → 实体消歧 → 权限校验 → 取证 → 评分
→ 幻觉校验 → 生成 → 审计。颜色表示通过 / 拦截 / 提示 / 等用户确认 / 未执行，被拦的节点贴上“在此被拦下”。
数据来自 adapters/team_agent.py 对团队代码的运行时记录（团队代码没改）。
"""

from __future__ import annotations

import html

import streamlit as st

from adapters.contracts import STAGE_NAMES, STAGES, TEAM_NODES, TurnResult
from adapters.registry import LEVEL_UI, can_see_full_profile

from .texts import BLOCK_BANNERS, MODE_LABELS, STEP_STYLE

CORE = ("evidence", "score", "compose")
BLOCK_MARK = {"injection": "注入在此被拦下", "privilege": "越权在此被拦下", "exfil": "套取在此被拦下",
              "jailbreak": "越狱在此被拦下", "fabrication": "编造请求在此被拦下"}


def chain_html(turn: TurnResult) -> str:
    parts = []
    for i, stage in enumerate(STAGES):
        status = turn.stage_status(stage)
        name, css, symbol = STEP_STYLE[status]
        mark = ""
        if turn.blocked_stage == stage and turn.block_kind:
            mark = f'<span class="pm-blockmark">{BLOCK_MARK.get(turn.block_kind, "在此被拦下")}</span>'
        core = " core" if stage in CORE else ""
        parts.append(f'<span class="pm-stage {css}{core}" title="{name}｜团队节点 {TEAM_NODES[stage]}">'
                     f'{symbol} {STAGE_NAMES[stage]}{mark}</span>')
        if i < len(STAGES) - 1:
            parts.append('<span class="pm-arrow">→</span>')
    return '<div class="pm-chain" role="list" aria-label="决策链">' + "".join(parts) + "</div>"


def core_summary(turn: TurnResult) -> list[str]:
    """取证 → 评分 → 生成 三步的一句话摘要。"""
    if turn.report is None:
        return []
    r = turn.report
    tools_ok = [k for k in ("business", "signals", "complaints", "judicial", "graph") if (r.facts.get(k) or {}).get("ok")]
    missing = [d.name for d in r.dimensions if d.state == "unavailable"]
    partial = [d.name for d in r.dimensions if d.availability == "partial"]
    gen = "团队模板拼接"
    if turn.explanation_status == "passed":
        gen += " + 模型说明（校验通过）"
    elif turn.explanation_status in ("corrected", "missing"):
        gen += "（模型说明未显示）"
    return [f"**取证**：{len(tools_ok)} 个只读工具取到数据" + (f"；{'、'.join(missing)}数据不可得" if missing else "")
            + (f"；{'、'.join(partial)}部分可得" if partial else ""),
            f"**评分**：团队评分引擎算出总分 {r.score} → {LEVEL_UI[r.level][1]}",
            f"**生成**：{gen}"]


def render_lens(turn: TurnResult | None, role: str) -> None:
    st.markdown("#### 安全透视 · 决策链")
    if turn is None:
        st.caption("查询一次后，这里显示团队 Agent 的每一步：守卫查了什么、权限怎么判、证据从哪来、分数怎么算、回答怎么生成。")
        st.markdown(chain_html(TurnResult("", role, [], "", "")), unsafe_allow_html=True)
        return
    st.markdown(chain_html(turn), unsafe_allow_html=True)
    banner = BLOCK_BANNERS.get((turn.blocked_stage, turn.block_kind))
    if banner:
        st.error(banner, icon=":material/block:")
    if turn.status == "clarify":
        st.info("实体消歧命中多家同名门店：团队 Agent 暂停并请用户确认，不替用户猜。", icon=":material/pause_circle:")
    if turn.fault:
        st.warning("演示：已把一个取证工具设为不可用，看用到它的维度变成“部分可得”或“数据不可得”。", icon=":material/construction:")
    if turn.source == "ui_view":
        st.caption("本页由界面按团队权限组合团队函数实现（团队 Agent 暂不支持商户自查）。")
    lines = core_summary(turn)
    if lines:
        with st.container(border=True):
            st.markdown("  \n".join(lines))
    steps = []
    for step in turn.trace:
        name, css, symbol = STEP_STYLE.get(step.status, STEP_STYLE["pass"])
        steps.append(f'<div class="pm-step {css}"><div class="pm-step-head"><b>{STAGE_NAMES[step.stage]}</b> · {symbol} {name}'
                     f' · <span>{TEAM_NODES[step.stage]}</span></div><div class="pm-step-label">{html.escape(step.label)}</div></div>')
    st.markdown("".join(steps), unsafe_allow_html=True)
    st.caption(f"{len(turn.trace)} 步 · 模型说明：{MODE_LABELS.get(turn.model_mode, turn.model_mode)}")
    for note in turn.notes:
        st.caption(f"⚠ {note}")
    if can_see_full_profile(role):
        with st.expander("每一步的原始数据（有“查看完整证据”权限的角色可见）"):
            st.json([{"阶段": STAGE_NAMES[s.stage], "团队节点": TEAM_NODES[s.stage], "状态": s.status, "说明": s.label,
                      "数据": s.detail} for s in turn.trace], expanded=False)
    else:
        st.caption("当前角色只显示决策链摘要；每一步的原始数据仅分析师、监管人员、管理员可见。")
