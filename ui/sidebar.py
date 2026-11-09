"""侧栏：身份与权限（角色、储值关系）、模型模式、演示控制、系统信息。"""

from __future__ import annotations

import inspect

import streamlit as st

from adapters.registry import PERM_NAMES, ROLE_DESC, ROLE_NAMES, ROLES, TOOL_WHITELIST, role_perms
from adapters.team_agent import FAULT_CHOICES
from agent.llm import MODES
from demo.cases import DEMO_CASES
from src import store

from .state import llm, merchant_options, rerun_for_new_role, reset_demo, start_case
from .texts import MODE_LABELS

# 新版 Streamlit 在 st.switch_page 换页时会清掉控件的值（默认 persist_state=None），角色会退回“消费者”。
# 侧栏这几个控件要在整个会话里保留；旧版没有这个参数，也没有换页清空的行为，就不传。
KEEP = {"persist_state": "session"} if "persist_state" in inspect.signature(st.radio).parameters else {}


def render_sidebar() -> None:
    options = merchant_options()
    with st.sidebar:
        st.markdown("### 身份与权限")
        st.radio("当前角色", list(ROLES), key="role", on_change=rerun_for_new_role,
                 format_func=lambda r: f"{ROLE_NAMES[r]}（{r}）", **KEEP)
        role = st.session_state["role"]
        st.caption(ROLE_DESC[role])
        st.caption("权限：" + "、".join(PERM_NAMES.get(p, p) for p in sorted(role_perms(role))))
        if role == "consumer":
            st.multiselect("本人有储值关系的商户（演示）", list(options), key="related", on_change=rerun_for_new_role,
                           format_func=lambda i: options[i], help="团队权限规则：消费者只能查与本人有储值关系的商户", **KEEP)
        elif role == "merchant":
            st.selectbox("本主体（演示商户身份）", list(options), key="own_merchant", format_func=lambda i: options[i], **KEEP)

        st.selectbox("模型说明（可选）", list(MODES), key="model_mode", format_func=lambda m: MODE_LABELS[m],
                     help="拦不拦、几分、什么等级都由团队代码决定；模型只给结果写一段说明，校验通过才显示", **KEEP)
        status = llm().status()
        st.caption(f"模型 {status['model']} · 已录制 {status['cassettes']} 条说明 · 密钥{'已配置' if status['key_configured'] else '未配置'}（回放不需要密钥）")

        st.divider()
        st.markdown("### 演示控制")
        st.caption("一键切换角色、填入问题并运行")
        active = st.session_state.get("case", "")
        for index, case in enumerate(DEMO_CASES, 1):
            st.button(f"{index}. {case.title}", key=f"demo_{case.key}", on_click=start_case, args=(case.key,),
                      type="primary" if case.key == active else "secondary", width="stretch",
                      help=f"角色：{ROLE_NAMES[case.role]}；问题：{case.query}")
        st.selectbox("演示：模拟数据源不可用", [""] + list(FAULT_CHOICES), key="fault",
                     format_func=lambda k: FAULT_CHOICES.get(k, "无（正常）"),
                     help="让一个取证工具返回“不可用”，看对应维度变成“部分可得”或“数据不可得”。"
                          "对之后的查询和证据回溯都生效，选“无（正常）”恢复；不改任何数据", **KEEP)
        st.button("重置演示", key="demo_reset", on_click=reset_demo, icon=":material/restart_alt:", width="stretch")

        st.divider()
        st.markdown("### 系统")
        st.caption(f"{len(TOOL_WHITELIST)} 个只读工具 · {len(ROLES)} 种角色（取自团队代码）")
        st.caption(f"数据：团队仿真数据 data/raw（{len(store.merchants())} 家商户）")
        st.caption("评分：团队评分引擎 src/risk_engine.py")
