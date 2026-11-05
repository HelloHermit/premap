"""界面自动化测试（Streamlit AppTest，不开浏览器）。

覆盖：项目名、固定页脚免责声明、页头数字（6 个只读工具、5 种角色）、五个一键演示、
安全透视的拦截位置、五种角色看到的内容不同、各页面能正常渲染。
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from agent.registry import ROLE_PAGES
from ui.texts import DISCLAIMER, PROJECT_NAME, PROJECT_SUBTITLE

TIMEOUT = 60
APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """界面测试一律不联网：模型模式固定为回放；没录过的自动改用规则与模板。"""
    monkeypatch.setenv("PREMAP_MODEL_MODE", "replay")
    monkeypatch.delenv("PREMAP_MODEL_API_KEY", raising=False)


def start() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=TIMEOUT)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def markdown_text(at: AppTest) -> str:
    return "\n".join(m.value for m in at.markdown)


def test_header_name_footer_and_numbers():
    at = start()
    text = markdown_text(at)
    assert PROJECT_NAME in text and PROJECT_SUBTITLE in text
    assert DISCLAIMER == "本系统输出为风险提示，不构成法律、投资或征信意见；演示数据均为脚本合成的仿真数据，不含真实企业信息。"
    assert f'<div class="pm-footer" role="contentinfo">{DISCLAIMER}</div>' in text
    assert "position: fixed" in text and "bottom: 0" in text
    assert "只读工具 <b>6 个</b>" in text and "角色 <b>5 种</b>" in text


def test_five_demo_buttons():
    at = start()
    labels = [b.label for b in at.sidebar.button]
    assert labels[:5] == ["1. 正常店", "2. 高危店", "3. 恶意提问", "4. 越权请求", "5. 重名店"]


@pytest.mark.parametrize("key,outcome,stage", [
    ("normal", "report", ""), ("high", "report", ""), ("inject", "blocked", "guard"),
    ("privilege", "blocked", "adjudicate"), ("samename", "need_choice", "")])
def test_demo_case_runs(key, outcome, stage):
    at = start()
    at.sidebar.button(key=f"demo_{key}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    turn = at.session_state["turn"]
    assert turn.outcome == outcome and turn.blocked_stage == stage
    text = markdown_text(at)
    assert "pm-chain" in text                      # 安全透视决策链已画出
    if stage == "guard":
        assert "注入在此被拦下" in text
    if stage == "adjudicate":
        assert "越权在此被拦下" in text
        assert at.session_state["role"] == "merchant"


def test_same_name_choice_then_report():
    at = start()
    at.sidebar.button(key="demo_samename").click().run()
    at.button(key="pick_S003").click().run()
    turn = at.session_state["turn"]
    assert turn.outcome == "report" and turn.report.store_id == "S003" and turn.report.level == "medium"


def test_report_has_five_dimensions_states_and_evidence():
    at = start()
    at.sidebar.button(key="demo_high").click().run()
    text = markdown_text(at)
    for name in ("经营稳定性", "投诉信号", "司法风险", "图谱关联", "门店经营面"):
        assert name in text
    assert '<span class="pm-total">85</span>' in text
    assert at.session_state["turn"].report.level == "high"
    # 每条结论都是可展开的，展开后是证据表（来源表 + 记录编号）
    assert len(at.expander) >= 10
    frames = [df.value for df in at.dataframe]
    assert frames and all("证据编号" in f.columns for f in frames)
    captions = [c.value for c in at.caption]
    assert sum("来源表：" in c and "取证工具：" in c for c in captions) >= 10   # 每条结论都写明证据来源
    assert any(c.startswith("查询汇总（Q-complaints-S002）") for c in captions)


def columns_after_high_case(role: str) -> set[str]:
    at = start()
    at.sidebar.button(key="demo_high").click().run()
    if role != "consumer":
        at.sidebar.radio(key="role").set_value(role).run()
    assert not at.exception, [e.value for e in at.exception]
    cols = set()
    for df in at.dataframe:
        cols |= set(df.value.columns)
    return cols, at


def test_roles_see_different_evidence():
    consumer_cols, consumer = columns_after_high_case("consumer")
    analyst_cols, analyst = columns_after_high_case("analyst")
    assert "内容" not in consumer_cols and "关联主体" not in consumer_cols   # 消费者看不到投诉原文、关联主体名称
    assert "内容" in analyst_cols and "关联主体" in analyst_cols             # 分析师能看到
    assert analyst.session_state["turn"].role == "analyst"                 # 切换角色后自动用新角色重跑
    consumer_labels = [e.label for e in consumer.expander]
    analyst_labels = [e.label for e in analyst.expander]
    assert not any("规则" in label for label in consumer_labels)           # 消费者不看规则得分
    assert any("规则" in label for label in analyst_labels)
    assert not any("原始数据" in label for label in consumer_labels)       # 决策链原始数据只给分析师等
    assert any("原始数据" in label for label in analyst_labels)


def test_merchant_sees_own_store_and_suggestions():
    at = start()
    at.sidebar.radio(key="role").set_value("merchant").run()
    target = [b for b in at.button if b.label == "查看本店报告"]
    assert target
    target[0].click().run()
    turn = at.session_state["turn"]
    assert turn.outcome == "report" and turn.report.store_id == "S001"
    assert "改进建议（商户自查）" in markdown_text(at)
    assert any("申请数据纠错" in b.label and b.disabled for b in at.button)


def test_role_pages_mapping():
    assert ROLE_PAGES["consumer"] == ("query", "about")
    assert ROLE_PAGES["merchant"] == ("query", "about")
    assert "overview" in ROLE_PAGES["regulator"] and "overview" in ROLE_PAGES["analyst"]
    assert "admin" in ROLE_PAGES["admin"] and all("admin" not in ROLE_PAGES[r] for r in ("consumer", "analyst", "regulator", "merchant"))
    assert len({tuple(v) for v in ROLE_PAGES.values()}) >= 4


def page_app(page_name: str, role: str) -> AppTest:
    """单独渲染某个页面（以指定角色）。"""
    source = ("import streamlit as st\nfrom ui import pages\nfrom ui.state import init_state\n"
              f"init_state()\nst.session_state['role'] = {role!r}\npages.{page_name}()\n")
    at = AppTest.from_string(source, default_timeout=TIMEOUT)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


@pytest.mark.parametrize("page_name,role,needle", [
    ("page_overview", "regulator", "辖区总览"),
    ("page_admin", "admin", "6 个只读工具"),
    ("page_eval", "analyst", "评测报告"),
    ("page_about", "consumer", "模型提议，代码裁决"),
])
def test_other_pages_render(page_name, role, needle):
    at = page_app(page_name, role)
    blob = "\n".join([m.value for m in at.markdown] + [h.value for h in at.subheader])
    assert needle in blob


def test_admin_page_lists_six_tools_and_five_role_matrix():
    at = page_app("page_admin", "admin")
    tools_table, matrix = at.dataframe[0].value, at.dataframe[1].value
    assert len(tools_table) == 6 and set(tools_table["只读"]) == {"是"}
    assert len(matrix) == 5
