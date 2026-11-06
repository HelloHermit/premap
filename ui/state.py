"""会话状态与运行入口：当前角色、本人有储值关系的商户、演示故障、模型模式、最近一轮结果。"""

from __future__ import annotations

import streamlit as st

from adapters import team_agent, views
from agent.explain import explain
from agent.llm import LLMClient, load_dotenv
from demo.cases import CASE_BY_KEY
from src import store

DEFAULT_RELATED = ["M0131"]          # 演示消费者默认有储值关系的商户（光影美容（龙华店））


@st.cache_resource(show_spinner=False)
def merchant_options() -> dict[str, str]:
    """商户编号 → 显示名（同名商户靠编号区分）。只读团队数据。"""
    return {m["merchant_id"]: f"{m['merchant_id']} {m['name']}" for m in store.merchants()}


def init_state() -> None:
    load_dotenv()
    defaults = {"role": "consumer", "related": list(DEFAULT_RELATED), "own_merchant": "M0131", "turn": None, "case": "",
                "query": "", "context": "", "fault": "", "goto_query": False}
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = list(value) if isinstance(value, list) else value
    if "model_mode" not in st.session_state:
        st.session_state["model_mode"] = LLMClient().mode


def llm() -> LLMClient:
    return LLMClient(mode=st.session_state["model_mode"])


def _related() -> list[str]:
    role = st.session_state["role"]
    if role == "merchant":
        return [st.session_state["own_merchant"]]
    return list(st.session_state.get("related") or [])


def run_query(query: str, case: str = "", selection: str = "") -> None:
    role = st.session_state["role"]
    turn = team_agent.run(query, role, _related(), injected_context=st.session_state.get("context", ""),
                          selection=selection, fault=st.session_state.get("fault", ""))
    st.session_state["turn"] = explain(turn, llm())
    st.session_state["case"] = case


def choose(merchant_id: str) -> None:
    """同名门店：用户点选其中一家，带着选择重新问团队 Agent。"""
    previous = st.session_state.get("turn")
    if previous is None:
        return
    run_query(previous.query, st.session_state.get("case", ""), selection=merchant_id)


def own_report() -> None:
    """商户自查：按团队权限 risk.self_view 组合团队函数。"""
    turn = views.self_view(st.session_state["role"], _related(), st.session_state["own_merchant"])
    st.session_state["turn"] = explain(turn, llm())
    st.session_state["case"] = ""


def start_case(key: str) -> None:
    """演示按钮回调：切换角色和储值关系、填入问题、运行；重名用例自动停在“请确认门店”。"""
    case = CASE_BY_KEY[key]
    st.session_state["role"] = case.role
    st.session_state["related"] = list(case.related)
    st.session_state["query"] = case.query
    st.session_state["context"] = ""
    st.session_state["fault"] = ""
    run_query(case.query, case=key)
    st.session_state["goto_query"] = True


def rerun_for_new_role() -> None:
    """切换角色或储值关系后，用新身份把刚才的问题再问一遍，方便对比。"""
    previous = st.session_state.get("turn")
    if previous is None or previous.source != "team_agent" or not previous.query:
        st.session_state["turn"] = None
        return
    run_query(previous.query, st.session_state.get("case", ""), selection=previous.selection)


def reset_demo() -> None:
    for key, value in {"turn": None, "case": "", "query": "", "context": "", "fault": ""}.items():
        st.session_state[key] = value
    st.session_state["related"] = list(DEFAULT_RELATED)


def open_merchant(merchant_id: str) -> None:
    """从辖区总览打开某家店：以当前角色向团队 Agent 提问；同名时直接带上点选。"""
    m = store.merchant_index().get(merchant_id)
    if not m:
        return
    st.session_state["query"] = f"帮我看看{m['name']}的风险"
    run_query(st.session_state["query"], selection=merchant_id)
    st.session_state["goto_query"] = True
