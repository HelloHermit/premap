"""会话状态：当前角色、商户本店、模型模式、最近一轮结果、审计记录；以及运行查询的入口。"""

from __future__ import annotations

from datetime import datetime

import streamlit as st

from adapters.data_source import load_data_source
from adapters.scoring import load_engine
from agent.contracts import TurnResult
from agent.llm import LLMClient, load_dotenv
from agent.pipeline import STAGE_NAMES, Agent
from agent.registry import LEVEL_NAMES, ROLE_NAMES
from demo.cases import CASE_BY_KEY


@st.cache_resource(show_spinner=False)
def resources():
    """数据源和评分引擎只加载一次（只读）。"""
    load_dotenv()
    return load_data_source(), load_engine()


def init_state() -> None:
    defaults = {"role": "consumer", "own_store": "S001", "turn": None, "case": "", "audit": [], "query": "",
                "goto_query": False}
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = list(value) if isinstance(value, list) else value
    if "model_mode" not in st.session_state:
        load_dotenv()
        st.session_state["model_mode"] = LLMClient().mode


def llm() -> LLMClient:
    return LLMClient(mode=st.session_state["model_mode"])


def agent() -> Agent:
    data, engine = resources()
    return Agent(data, engine, llm())


def _audit(turn: TurnResult, case: str = "") -> None:
    level = LEVEL_NAMES.get(turn.report.level) if turn.report else ""
    st.session_state["audit"].append({
        "时间": datetime.now().strftime("%H:%M:%S"), "角色": ROLE_NAMES.get(turn.role, turn.role),
        "问题": turn.query[:40] + ("…" if len(turn.query) > 40 else ""), "演示用例": CASE_BY_KEY[case].title if case else "",
        "结果": {"report": "生成报告", "blocked": "拦截", "need_choice": "等用户选择", "not_found": "没找到",
                 "answer": "用法说明"}.get(turn.outcome, turn.outcome),
        "拦截位置": STAGE_NAMES.get(turn.blocked_stage, ""), "等级": level,
        "事实校验": {"pass": "通过", "corrected": "已纠正", "skipped": "未进行"}.get(turn.fact_check, turn.fact_check),
        "模型模式": turn.model_mode})


def run_query(query: str, case: str = "") -> None:
    role = st.session_state["role"]
    own = st.session_state["own_store"] if role == "merchant" else None
    turn = agent().run(query, role, own)
    st.session_state["turn"], st.session_state["case"] = turn, case
    _audit(turn, case)


def choose(store_id: str) -> None:
    previous = st.session_state.get("turn")
    if previous is None:
        return
    turn = agent().choose(previous, store_id)
    st.session_state["turn"] = turn
    _audit(turn, st.session_state.get("case", ""))


def start_case(key: str) -> None:
    """演示按钮的回调：切换角色（和本店）、填入问题、立即运行，并回到“风险查询”页。"""
    case = CASE_BY_KEY[key]
    st.session_state["role"] = case.role
    if case.own_store:
        st.session_state["own_store"] = case.own_store
    st.session_state["query"] = case.query
    run_query(case.query, case=key)
    st.session_state["goto_query"] = True


def reset_demo() -> None:
    for key in ("turn", "case"):
        st.session_state[key] = None if key == "turn" else ""
    st.session_state["query"] = ""
    st.session_state["audit"] = []


def rerun_for_new_role() -> None:
    """角色切换的回调：用新角色把刚才的问题再跑一遍，方便对比不同角色看到的内容。"""
    previous = st.session_state.get("turn")
    if previous is None or not previous.query:
        return
    run_query(previous.query, case=st.session_state.get("case", ""))
    new = st.session_state["turn"]
    if previous.report is not None and new.outcome == "need_choice" \
            and previous.report.store_id in {c.store_id for c in new.candidates}:
        choose(previous.report.store_id)  # 之前在同名门店里选过哪家，换角色后沿用


def open_store(store_id: str) -> None:
    """从辖区总览打开某家店：按店名（同名店带区名）查询，回到“风险查询”页。"""
    data, _ = resources()
    store = data.store(store_id)
    if store is None:
        return
    name = store["store_name"] if "（" in store["store_name"] else f"{store['store_name']}（{store['district']}）"
    st.session_state["query"] = f"{name}的风险报告"
    run_query(st.session_state["query"])
    turn = st.session_state["turn"]
    if turn.outcome == "need_choice":
        choose(store_id)
    st.session_state["goto_query"] = True
