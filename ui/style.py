"""页面样式：项目名页头、固定在页面底部的免责声明、决策链和报告用到的小组件样式。"""

from __future__ import annotations

import html
import re

import streamlit as st

from adapters.registry import ROLES, TOOL_WHITELIST

from .texts import DISCLAIMER, PROJECT_NAME, PROJECT_SUBTITLE

CSS = """
<style>
:root {
  --pm-ok: #1b7a3a; --pm-ok-bg: #e7f4ec;
  --pm-bad: #b3261e; --pm-bad-bg: #fbe9e7;
  --pm-warn: #8a5a00; --pm-warn-bg: #fff3d6;
  --pm-wait: #1f5f8b; --pm-wait-bg: #e6f0f8;
  --pm-off: #6b7280; --pm-off-bg: #f1f2f4;
  --pm-line: #d9dde3; --pm-ink: #1e2329; --pm-muted: #5c6470;
}
/* 给固定页脚留出位置，内容不会被挡住 */
[data-testid="stMainBlockContainer"], .block-container { padding-top: 3rem; padding-bottom: 6rem; }
[data-testid="stSidebarContent"] { padding-bottom: 5rem; }
.pm-footer {
  position: fixed; left: 0; right: 0; bottom: 0; z-index: 1000001;
  background: #fffdf5; border-top: 1px solid #e8dcae; color: #4a3b00;
  font-size: 0.82rem; line-height: 1.45; padding: 8px 16px; text-align: center;
}
.pm-header { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 14px; margin: 0 0 6px; }
.pm-header h1 { font-size: 1.9rem; margin: 0; padding: 0; color: var(--pm-ink); letter-spacing: 0.04em; }
.pm-header .pm-sub { font-size: 1.05rem; color: var(--pm-muted); }
.pm-facts { display: flex; flex-wrap: wrap; gap: 6px; margin: 2px 0 10px; }
.pm-fact { font-size: 0.8rem; border: 1px solid var(--pm-line); border-radius: 999px; padding: 1px 10px; color: var(--pm-muted); background: #fff; }
.pm-fact b { color: var(--pm-ink); }
/* 决策链 */
.pm-chain { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; margin: 4px 0 10px; }
.pm-stage { border-radius: 8px; padding: 4px 8px; font-size: 0.82rem; border: 1px solid transparent; white-space: nowrap; }
.pm-stage.ok { background: var(--pm-ok-bg); color: var(--pm-ok); border-color: #b9dfc6; }
.pm-stage.bad { background: var(--pm-bad-bg); color: var(--pm-bad); border-color: #f0b9b2; font-weight: 700; }
.pm-stage.warn { background: var(--pm-warn-bg); color: var(--pm-warn); border-color: #f0d58f; }
.pm-stage.wait { background: var(--pm-wait-bg); color: var(--pm-wait); border-color: #b8d2e8; }
.pm-stage.off { background: var(--pm-off-bg); color: var(--pm-off); border-style: dashed; border-color: #cfd3d9; }
.pm-stage.core { box-shadow: inset 0 -2px 0 rgba(31,95,139,0.35); }
.pm-arrow { color: #9aa1ab; font-size: 0.8rem; }
.pm-step { border-left: 3px solid var(--pm-line); padding: 2px 0 2px 10px; margin: 0 0 6px; }
.pm-step.ok { border-color: #7cc49a; } .pm-step.bad { border-color: var(--pm-bad); }
.pm-step.warn { border-color: #e2b23c; } .pm-step.wait { border-color: #6aa3cf; }
.pm-step .pm-step-head { font-size: 0.78rem; color: var(--pm-muted); }
.pm-step .pm-step-head b { color: var(--pm-ink); }
.pm-step .pm-step-label { font-size: 0.88rem; color: var(--pm-ink); word-break: break-word; }
.pm-blockmark { display: inline-block; background: var(--pm-bad); color: #fff; border-radius: 4px; font-size: 0.72rem; padding: 0 6px; margin-left: 6px; }
/* 报告 */
.pm-score { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.pm-score .pm-total { font-size: 2.6rem; font-weight: 700; line-height: 1; color: var(--pm-ink); }
.pm-score .pm-of { color: var(--pm-muted); }
.pm-gauge { position: relative; height: 12px; border-radius: 6px; margin: 10px 0 4px;
  background: linear-gradient(90deg, #cfe9d8 0 35%, #fbe3b0 35% 65%, #f6c3bd 65% 100%); }
.pm-gauge .pm-needle { position: absolute; top: -4px; width: 4px; height: 20px; border-radius: 2px; background: var(--pm-ink); transform: translateX(-2px); }
.pm-gauge-legend { display: flex; justify-content: space-between; font-size: 0.75rem; color: var(--pm-muted); }
.pm-bar { height: 8px; border-radius: 4px; background: #eef0f3; overflow: hidden; margin-top: 4px; }
.pm-bar span { display: block; height: 100%; background: #6b8fb0; }
.pm-bar.abnormal span { background: #d0645a; }
.pm-bar.unavailable { background: repeating-linear-gradient(45deg, #eef0f3 0 6px, #e1e4e8 6px 12px); }
.pm-partial { font-size: 0.7rem; color: var(--pm-warn); border: 1px solid #f0d58f; background: var(--pm-warn-bg); border-radius: 4px; padding: 0 4px; margin-left: 4px; white-space: nowrap; }
.pm-sim { font-size: 0.72rem; color: #8a5a00; border: 1px solid #f0d58f; background: #fff8e6; border-radius: 4px; padding: 0 5px; margin-left: 6px; vertical-align: middle; }
@media (max-width: 640px) {
  .pm-header h1 { font-size: 1.5rem; }
  .pm-footer { font-size: 0.74rem; padding: 6px 10px; }
  .pm-score .pm-total { font-size: 2.1rem; }
}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def header(role_name: str, mode_label: str, data_label: str) -> None:
    facts = [("只读工具", f"{len(TOOL_WHITELIST)} 个"), ("角色", f"{len(ROLES)} 种"), ("当前角色", role_name),
             ("模型说明", mode_label), ("数据", data_label)]
    chips = "".join(f'<span class="pm-fact">{html.escape(k)} <b>{html.escape(v)}</b></span>' for k, v in facts)
    st.markdown(f'<div class="pm-header"><h1>{PROJECT_NAME}</h1><span class="pm-sub">{PROJECT_SUBTITLE}</span></div>'
                f'<div class="pm-facts">{chips}</div>', unsafe_allow_html=True)


def footer() -> None:
    st.markdown(f'<div class="pm-footer" role="contentinfo">{html.escape(DISCLAIMER)}</div>', unsafe_allow_html=True)


def sim_tag() -> str:
    return '<span class="pm-sim">仿真</span>'


MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-!|>~<])")


def md_escape(text: str) -> str:
    """按纯文本显示：转义 Markdown 符号，链接、标题等都不会生效。"""
    return MD_SPECIAL.sub(r"\\\1", text or "")


def md_table(header, rows) -> str:
    """静态说明表用 Markdown 表格：窄栏里也会自动换行（st.dataframe 会把长文字截断）。只给界面自己的文案用。"""
    cell = lambda v: str(v).replace("|", "｜").replace("\n", " ")  # noqa: E731
    lines = ["| " + " | ".join(cell(h) for h in header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(lines)
