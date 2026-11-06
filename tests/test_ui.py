"""界面自动化测试（Streamlit AppTest，不开浏览器）。

覆盖：项目名、固定页脚免责声明、页头数字（6 个只读工具、5 种角色，取自团队代码）、五个一键演示、
安全透视的拦截位置、重名点选、五种角色看到的页面和证据不同、各页面能渲染。
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ui.texts import DISCLAIMER, PROJECT_NAME, PROJECT_SUBTITLE

TIMEOUT = 60
APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """界面测试一律用回放模式，不联网。"""
    monkeypatch.setenv("PREMAP_MODEL_MODE", "replay")
    for name in ("LLM_API_KEY", "PREMAP_MODEL_API_KEY", "MOCK_MODE"):
        monkeypatch.delenv(name, raising=False)


def start() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=TIMEOUT)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def text_of(at: AppTest) -> str:
    return "\n".join(m.value for m in at.markdown)


def test_header_name_footer_and_numbers():
    at = start()
    text = text_of(at)
    assert PROJECT_NAME in text and PROJECT_SUBTITLE in text
    assert DISCLAIMER == "本系统输出为风险提示，不构成法律、投资或征信意见；演示数据均为脚本合成的仿真数据，不含真实企业信息。"
    assert f'<div class="pm-footer" role="contentinfo">{DISCLAIMER}</div>' in text
    assert "position: fixed" in text and "bottom: 0" in text
    assert "只读工具 <b>6 个</b>" in text and "角色 <b>5 种</b>" in text


def test_five_demo_buttons():
    at = start()
    assert [b.label for b in at.sidebar.button][:5] == ["1. 正常店", "2. 高危店", "3. 恶意提问", "4. 越权请求", "5. 重名店"]


@pytest.mark.parametrize("key,status,stage,mark", [
    ("normal", "ok", "", ""), ("high", "ok", "", ""), ("inject", "refused", "guard", "注入在此被拦下"),
    ("privilege", "refused", "permission", "越权在此被拦下"), ("samename", "clarify", "", "")])
def test_demo_case_runs(key, status, stage, mark):
    at = start()
    at.sidebar.button(key=f"demo_{key}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    turn = at.session_state["turn"]
    assert turn.status == status and turn.blocked_stage == stage
    text = text_of(at)
    assert "pm-chain" in text
    if mark:
        assert mark in text
    if status == "ok":
        assert turn.explanation_status == "passed"                 # 回放录制里有说明，且通过校验


def test_same_name_choice_then_report():
    at = start()
    at.sidebar.button(key="demo_samename").click().run()
    at.button(key="pick_M0215").click().run()
    turn = at.session_state["turn"]
    assert turn.status == "ok" and turn.report.merchant_id == "M0215" and turn.report.score == 69


def test_report_dimensions_states_and_evidence_sources():
    at = start()
    at.sidebar.button(key="demo_high").click().run()
    text = text_of(at)
    for name in ("经营稳定性", "投诉信号", "司法风险", "图谱关联", "门店经营面"):
        assert name in text
    assert '<span class="pm-total">68</span>' in text
    conclusions = [e for e in at.expander if e.label.startswith("结论：")]
    assert len(conclusions) >= 8
    captions = [c.value for c in at.caption]
    assert sum(c.startswith("来源编号") for c in captions) == len(conclusions)     # 每条结论都写明来源


def evidence_frames(at: AppTest) -> int:
    return sum(1 for df in at.dataframe if any("投诉编号" in c or "案号" in c or "月份" in c for c in df.value.columns))


def test_roles_see_different_content():
    consumer = start()
    consumer.sidebar.button(key="demo_high").click().run()
    assert evidence_frames(consumer) == 0                               # 消费者看不到原始记录
    assert not any("原始数据" in e.label for e in consumer.expander)
    consumer.sidebar.radio(key="role").set_value("analyst").run()      # 同一会话切到分析师：自动用新身份重问
    assert consumer.session_state["turn"].role == "analyst"
    assert evidence_frames(consumer) > 0
    assert any("原始数据" in e.label for e in consumer.expander)


def test_privilege_case_then_switch_to_analyst():
    at = start()
    at.sidebar.button(key="demo_privilege").click().run()
    assert at.session_state["turn"].status == "refused"
    at.sidebar.radio(key="role").set_value("analyst").run()
    assert at.session_state["turn"].status == "ok"                      # 同一句话，分析师有权限


def page_app(page_name: str, role: str, **state) -> AppTest:
    lines = ["import streamlit as st", "from ui import pages", "from ui.state import init_state", "init_state()",
             f"st.session_state['role'] = {role!r}"]
    lines += [f"st.session_state[{k!r}] = {v!r}" for k, v in state.items()]
    lines.append(f"pages.{page_name}()")
    at = AppTest.from_string("\n".join(lines) + "\n", default_timeout=TIMEOUT)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


@pytest.mark.parametrize("page_name,role,needle", [
    ("page_overview", "regulator", "辖区总览"), ("page_audit", "admin", "审计日志"),
    ("page_config", "admin", "6 个只读工具"), ("page_eval", "analyst", "评测报告"),
    ("page_about", "consumer", "设计原则"), ("page_self", "merchant", "本店自查")])
def test_pages_render(page_name, role, needle):
    at = page_app(page_name, role)
    assert needle in "\n".join([m.value for m in at.markdown] + [h.value for h in at.subheader])


def test_pages_refuse_roles_without_permission():
    at = page_app("page_overview", "consumer")
    assert any("权限不足" in e.value for e in at.error)
    at = page_app("page_config", "regulator")
    assert any("权限不足" in e.value for e in at.error)


def test_merchant_self_view():
    at = page_app("page_self", "merchant", own_merchant="M0131")
    at.button[0].click().run()
    turn = at.session_state["turn"]
    assert turn.source == "ui_view" and turn.report.merchant_id == "M0131" and turn.report.score == 11
    assert "改进建议（商户自查）" in text_of(at)
    assert any("申请数据纠错" in b.label and b.disabled for b in at.button)


def test_overview_export_only_for_export_roles():
    analyst = page_app("page_overview", "analyst")
    assert len(analyst.get("download_button")) == 1
    admin = page_app("page_overview", "admin")
    assert len(admin.get("download_button")) == 1
    assert len(analyst.dataframe[0].value) > 0
