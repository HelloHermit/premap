"""侧栏：身份与模式、演示控制（五个一键用例）、系统信息。"""

from __future__ import annotations

import streamlit as st

from agent.llm import MODES
from agent.registry import ROLE_DESC, ROLE_NAMES, ROLES, TOOLS
from demo.cases import DEMO_CASES

from .state import llm, rerun_for_new_role, reset_demo, resources, start_case
from .texts import MODE_LABELS


def render_sidebar() -> None:
    data, engine = resources()
    with st.sidebar:
        st.markdown("### 身份与模式")
        st.radio("当前角色", [key for key, _, _ in ROLES], key="role", on_change=rerun_for_new_role,
                 format_func=lambda k: f"{ROLE_NAMES[k]}（{k}）")
        role = st.session_state["role"]
        st.caption(ROLE_DESC[role])
        if role == "merchant":
            stores = {s["store_id"]: s for s in data.stores()}
            st.selectbox("本店（演示用商户身份）", list(stores), key="own_store", on_change=rerun_for_new_role,
                         format_func=lambda i: f"{i} {stores[i]['store_name']}（{stores[i]['district']}）")
        st.selectbox("模型模式", list(MODES), key="model_mode", format_func=lambda m: MODE_LABELS[m])
        status = llm().status()
        key_text = "已配置" if status["key_configured"] else "未配置"
        st.caption(f"模型 {status['model']} · 已录制 {status['cassettes']} 条回复 · 密钥{key_text}（回放不需要密钥）")
        if status["mode"] in ("live", "record") and not status["key_configured"]:
            st.warning("没有配置密钥：本次会自动改用规则与模板，结果仍可用。", icon=":material/key_off:")

        st.divider()
        st.markdown("### 演示控制")
        st.caption("一键切换角色、填入问题并运行")
        active = st.session_state.get("case", "")
        for index, case in enumerate(DEMO_CASES, 1):
            st.button(f"{index}. {case.title}", key=f"demo_{case.key}", on_click=start_case, args=(case.key,),
                      type="primary" if case.key == active else "secondary", width="stretch",
                      help=f"角色：{ROLE_NAMES[case.role]}；问题：{case.query}")
        st.button("重置演示", key="demo_reset", on_click=reset_demo, icon=":material/restart_alt:", width="stretch")

        st.divider()
        st.markdown("### 系统")
        st.caption(f"{len(TOOLS)} 个只读工具 · {len(ROLES)} 种角色")
        st.caption(f"数据：{data.label}")
        st.caption(f"评分：{engine.name}")
        for warning in data.warnings:
            st.warning(warning)
