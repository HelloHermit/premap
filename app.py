"""曲突徙薪：面向预付式消费的事前风险预警智能体 —— Streamlit 入口。

运行：streamlit run app.py（默认“回放录制”模式，不联网也能演示）。
页面结构：顶部是项目名和关键数字，侧栏是身份、模型模式和演示控制，底部固定免责声明。
"""

import streamlit as st

from ui.texts import PAGE_TITLE

st.set_page_config(page_title=PAGE_TITLE, page_icon="🧯", layout="wide", initial_sidebar_state="auto")

from agent.registry import ROLE_NAMES  # noqa: E402
from ui.pages import pages_for  # noqa: E402
from ui.sidebar import render_sidebar  # noqa: E402
from ui.state import init_state, resources  # noqa: E402
from ui.style import footer, header, inject_css  # noqa: E402
from ui.texts import MODE_LABELS  # noqa: E402

init_state()
inject_css()
render_sidebar()

role = st.session_state["role"]
pages = pages_for(role)
current = st.navigation(list(pages.values()), position="top")
data, _ = resources()
header(ROLE_NAMES[role], MODE_LABELS[st.session_state["model_mode"]].split("（")[0],
       "替身仿真数据" if data.kind == "standin" else "仿真数据")
if st.session_state.get("goto_query"):
    st.session_state["goto_query"] = False
    if current.url_path != "query":
        st.switch_page(pages["query"])
current.run()
footer()
