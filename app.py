"""曲突徙薪：面向预付式消费的事前风险预警智能体 —— Streamlit 入口。

运行：streamlit run app.py
底层是团队起步包的后端（src/）：团队 Agent、6 个只读工具、五维评分引擎、权限、守卫、审计，界面不改它们。
页头是项目名和关键数字，侧栏是身份、模型说明模式和演示控制，底部固定免责声明。
"""

import streamlit as st

from ui.texts import PAGE_TITLE

st.set_page_config(page_title=PAGE_TITLE, page_icon="🧯", layout="wide", initial_sidebar_state="auto")

from adapters.registry import ROLE_NAMES  # noqa: E402
from src import store  # noqa: E402
from ui.pages import pages_for_role  # noqa: E402
from ui.sidebar import render_sidebar  # noqa: E402
from ui.state import init_state  # noqa: E402
from ui.style import footer, header, inject_css  # noqa: E402
from ui.texts import MODE_LABELS  # noqa: E402

init_state()
inject_css()
if not store.is_data_ready():
    st.error("数据未就绪：请先运行 python data/generators/gen_mock_data.py --merchants 500 --seed 42")
    footer()
    st.stop()
render_sidebar()

role = st.session_state["role"]
pages = pages_for_role(role)
current = st.navigation(list(pages.values()), position="top")
header(ROLE_NAMES[role], MODE_LABELS[st.session_state["model_mode"]].split("（")[0], f"团队仿真数据 {len(store.merchants())} 家")
for flag, target in (("goto_query", "query"), ("goto_backtrack", "backtrack")):
    if st.session_state.get(flag):
        st.session_state[flag] = False
        if current.url_path != target and target in pages:
            st.switch_page(pages[target])
current.run()
footer()
