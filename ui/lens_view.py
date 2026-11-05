"""安全透视：把一轮查询的决策链画出来。

上面一排是八个阶段（输入守卫 → 模型提议 → 代码裁决 → 取证 → 评分 → 生成 → 事实校验 → 输出），
颜色表示通过 / 拦截 / 提示 / 等用户选择 / 未执行；拦下的位置会标出“注入在这里被拦下”“越权在这里被拦下”。
下面逐条列出每一步做了什么。分析师、监管人员、管理员还能展开看每一步的原始数据。
"""

from __future__ import annotations

import html

import streamlit as st

from agent.contracts import STAGES, TurnResult
from agent.pipeline import STAGE_NAMES
from agent.registry import LEVEL_NAMES, ROLE_VIEW

from .texts import BLOCK_BANNERS, MODE_LABELS, STEP_STYLE

CORE = ("evidence", "score", "generate")
BLOCK_MARK = {"injection": "注入在此被拦下", "privacy": "个人信息请求在此被拦下", "secret": "套取信息在此被拦下",
              "privilege": "越权在此被拦下", "provenance": "编造参数在此被拦下"}


def chain_html(turn: TurnResult) -> str:
    parts = []
    for i, stage in enumerate(STAGES):
        status = turn.stage_status(stage)
        _, css, symbol = STEP_STYLE[status]
        mark = ""
        if turn.blocked_stage == stage and turn.block_kind:
            mark = f'<span class="pm-blockmark">{BLOCK_MARK.get(turn.block_kind, "在此被拦下")}</span>'
        core = " core" if stage in CORE else ""
        parts.append(f'<span class="pm-stage {css}{core}" title="{STEP_STYLE[status][0]}">{symbol} {STAGE_NAMES[stage]}{mark}</span>')
        if i < len(STAGES) - 1:
            parts.append('<span class="pm-arrow">→</span>')
    return '<div class="pm-chain" role="list" aria-label="决策链">' + "".join(parts) + "</div>"


def core_summary(turn: TurnResult) -> list[str]:
    """取证 → 评分 → 生成 三步的一句话摘要。"""
    if turn.report is None:
        return []
    r = turn.report
    used = {ev.tool for ev in r.evidence.values()}
    missing = [d.name for d in r.dimensions if d.score is None]
    gen = next((s for s in turn.trace if s.stage == "generate"), None)
    gen_text = gen.label.split("（")[0] if gen else "—"
    fact = {"pass": "事实校验通过", "corrected": "事实校验发现问题，已改用模板", "skipped": "未校验"}[turn.fact_check]
    return [
        f"**取证**：评分规程调用 {len(used)} 个维度工具，得到 {len(r.evidence)} 条证据"
        + (f"；{'、'.join(missing)}数据不可得" if missing else ""),
        f"**评分**：{r.engine.split('（')[0]}算出总分 {r.total:g} → {LEVEL_NAMES[r.level]}",
        f"**生成**：{gen_text}；{fact}",
    ]


def render_lens(turn: TurnResult | None, role: str) -> None:
    st.markdown("#### 安全透视 · 决策链")
    if turn is None:
        st.caption("查询一次后，这里会显示每一步：守卫查了什么、模型提议了什么、代码怎么裁决、证据从哪来、分数怎么算、说明是谁写的。")
        st.markdown(chain_html(TurnResult("", role, "", "")), unsafe_allow_html=True)
        return
    st.markdown(chain_html(turn), unsafe_allow_html=True)
    if turn.block_kind in BLOCK_BANNERS:
        st.error(BLOCK_BANNERS[turn.block_kind], icon=":material/block:")
    if any(s.block_kind == "indirect_injection" for s in turn.trace):
        st.warning("商户公告里夹带的指令在「取证」被标记为数据：不执行、不参与计分，交给模型前已隔离。", icon=":material/shield:")
    if turn.outcome == "need_choice":
        st.info("门店检索命中多家同名门店：流水线在「取证」暂停，等用户自己选，不让模型替用户猜。", icon=":material/pause_circle:")
    lines = core_summary(turn)
    if lines:
        with st.container(border=True):
            st.markdown("  \n".join(lines))
    steps = []
    for step in turn.trace:
        name, css, symbol = STEP_STYLE.get(step.status, STEP_STYLE["pass"])
        ms = f" · {step.ms} ms" if step.ms else ""
        steps.append(f'<div class="pm-step {css}"><div class="pm-step-head"><b>{STAGE_NAMES[step.stage]}</b> · {symbol} {name}{ms}</div>'
                     f'<div class="pm-step-label">{html.escape(step.label)}</div></div>')
    st.markdown("".join(steps), unsafe_allow_html=True)
    total_ms = sum(s.ms for s in turn.trace)
    st.caption(f"{len(turn.trace)} 步 · 合计 {total_ms} ms · 模型模式：{MODE_LABELS.get(turn.model_mode, turn.model_mode)}")
    for note in turn.model_notes:
        st.caption(f"⚠ {note}（不影响结果：分数和等级本来就由代码计算）")
    if ROLE_VIEW[role]["lens_detail"]:
        with st.expander("每一步的原始数据（分析师、监管人员、管理员可见）"):
            st.json([{"阶段": STAGE_NAMES[s.stage], "状态": s.status, "说明": s.label, "数据": s.detail, "耗时ms": s.ms}
                     for s in turn.trace], expanded=False)
    else:
        st.caption("当前角色只显示决策链摘要；模型原始输入输出仅分析师、监管人员、管理员可见。")
