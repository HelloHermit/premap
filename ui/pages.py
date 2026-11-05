"""各页面。哪个角色能进哪些页面，由 agent/registry.py 的 ROLE_PAGES 决定。"""

from __future__ import annotations

import html
import json
import re

import streamlit as st

from adapters.scoring import score_all
from agent.contracts import TurnResult
from agent.llm import MODE_NAMES
from agent.pipeline import STAGE_NAMES
from agent.registry import (DIMENSIONS, LEVEL_NAMES, LEVEL_RULE_TEXT, PAGES, PERMISSIONS, PERSONAL_FIELDS, ROLE_DESC,
                            ROLE_NAMES, ROLE_PAGES, ROLES, TABLES, TOOLS)
from demo.cases import CASE_BY_KEY

from .lens_view import render_lens
from .report_view import render_report, store_title
from .state import choose, llm, open_store, resources, run_query
from .style import sim_tag
from .texts import LEVEL_STYLE, NEXT_STEPS, PROJECT_FULL_NAME, STATE_STYLE

MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-!|>~<])")


def md_escape(text: str) -> str:
    """模型写的文字按纯文本显示：转义 Markdown 符号，链接、标题等都不会生效。"""
    return MD_SPECIAL.sub(r"\\\1", text or "")


# ---------------------------------------------------------------------- 风险查询
def _submit_query() -> None:
    query = (st.session_state.get("query") or "").strip()
    if query:
        st.session_state["case"] = ""
        run_query(query)


def _own_report() -> None:
    st.session_state["query"] = "本店的风险报告"
    _submit_query()


def _render_turn(turn: TurnResult | None) -> None:
    if turn is None:
        st.info("在上面输入门店名称，或点左侧“演示控制”里的按钮。所有门店都是脚本合成的仿真数据。", icon=":material/search:")
        return
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(md_escape(turn.query))
    with st.chat_message("assistant", avatar=":material/shield:"):
        badges = st.container(horizontal=True)
        if turn.outcome == "blocked":
            badges.badge(f"已拦截 · {STAGE_NAMES.get(turn.blocked_stage, '')}", icon=":material/block:", color="red")
        elif turn.outcome == "need_choice":
            badges.badge("请选择门店", icon=":material/pause_circle:", color="blue")
        elif turn.outcome == "report" and turn.report:
            name, color, icon = LEVEL_STYLE[turn.report.level]
            badges.badge(f"{name} · {turn.report.total:g} 分", icon=icon, color=color)
        elif turn.outcome == "not_found":
            badges.badge("没有找到", color="gray")
        if turn.fact_check == "corrected":
            badges.badge("说明已由代码模板重写", icon=":material/fact_check:", color="orange")
        st.markdown(md_escape(turn.reply))
    if turn.outcome == "need_choice":
        st.markdown("**请选择门店**　同名门店分属不同经营主体，系统不替你猜。")
        cols = st.columns(len(turn.candidates))
        for col, c in zip(cols, turn.candidates):
            with col, st.container(border=True):
                st.markdown(f"**{html.escape(c.store_name)}** {sim_tag()}", unsafe_allow_html=True)
                st.caption(f"{c.district} · {c.address}")
                st.caption(f"经营主体：{c.merchant_masked}（部分隐去）· {c.established} 成立 · {c.category}")
                st.button("查这一家", key=f"pick_{c.store_id}", on_click=choose, args=(c.store_id,), type="primary")
    if turn.report is not None:
        render_report(turn.report, turn.role, turn.focus)


def page_query() -> None:
    role = st.session_state["role"]
    data, _ = resources()
    if role == "merchant":
        own = data.store(st.session_state["own_store"])
        st.subheader("本店自查")
        row = st.container(horizontal=True, vertical_alignment="center")
        row.caption(f"当前商户身份：{own['store_name']}（{own['district']}）。商户只能查看本店。")
        row.button("查看本店报告", on_click=_own_report, icon=":material/storefront:")
    else:
        st.subheader("风险查询")
    with st.form("ask", border=False):
        cols = st.columns([6, 1], vertical_alignment="bottom")
        cols[0].text_input("门店名称或问题", key="query",
                           placeholder="例如：栖木瑜伽（云杉路店）想办一张两年的年卡，靠谱吗？")
        cols[1].form_submit_button("查询", type="primary", width="stretch", on_click=_submit_query)
    turn = st.session_state.get("turn")
    case = st.session_state.get("case")
    if case and turn is not None:
        st.info(f"讲解要点（{CASE_BY_KEY[case].title}）：{CASE_BY_KEY[case].talking_point}", icon=":material/campaign:")
    left, right = st.columns([3, 2], gap="large")
    with left:
        _render_turn(turn)
    with right:
        render_lens(turn, turn.role if turn else role)


# ---------------------------------------------------------------------- 辖区总览
def page_overview() -> None:
    data, engine = resources()
    reports = score_all(data, engine)
    st.subheader("辖区总览")
    st.caption(f"{data.meta.get('city', '仿真城市')} · 数据截至 {data.as_of} · 批量评分只用代码（评分规程 + 评分规则），不调用大模型")
    counts = {lv: sum(1 for r in reports if r.level == lv) for lv in ("high", "medium", "low")}
    cols = st.columns(5)
    cols[0].metric("门店", len(reports))
    cols[1].metric("高危", counts["high"])
    cols[2].metric("中危", counts["medium"])
    cols[3].metric("低危", counts["low"])
    cols[4].metric("有维度数据不可得", sum(1 for r in reports if r.unavailable))
    districts = sorted({r.district for r in reports})
    f1, f2 = st.columns(2)
    chosen_districts = f1.multiselect("区域", districts, default=districts)
    chosen_levels = f2.multiselect("等级", ["高危", "中危", "低危"], default=["高危", "中危", "低危"])
    rows = []
    for r in sorted(reports, key=lambda r: -r.total):
        if r.district not in chosen_districts or LEVEL_NAMES[r.level] not in chosen_levels:
            continue
        top = max((f for d in r.dimensions for f in d.findings), key=lambda f: f.points, default=None)
        row = {"门店（仿真）": store_title(r), "总分": r.total, "等级": LEVEL_NAMES[r.level],
               "主要结论": top.text if top and top.points else "无明显风险信号"}
        for d in r.dimensions:
            row[d.name] = f"{STATE_STYLE[d.state][2]} {'—' if d.score is None else f'{d.score:g}'}"
        row.update({"区域": r.district, "类别": r.category, "编号": r.store_id})
        rows.append(row)
    st.dataframe(rows, hide_index=True, width="stretch",
                 column_config={"总分": st.column_config.ProgressColumn("总分", min_value=0, max_value=100, format="%d")})
    st.caption(f"维度符号：✓ 正常　! 异常　? 数据不可得。等级线：{LEVEL_RULE_TEXT}。")
    ids = [r["编号"] for r in rows]
    if ids:
        by_id = {r.store_id: r for r in reports}
        row = st.container(horizontal=True, vertical_alignment="bottom")
        pick = row.selectbox("打开某家店的完整报告", ids, format_func=lambda i: f"{i} {store_title(by_id[i])}")
        row.button("在风险查询页打开", on_click=open_store, args=(pick,), icon=":material/open_in_new:")


# ---------------------------------------------------------------------- 系统管理
PERM_TEXT = {("any", "full"): "任意门店 · 可看明细", ("any", "summary"): "任意门店 · 只看汇总",
             ("own", "full"): "仅本店 · 可看明细", ("own", "summary"): "仅本店 · 只看汇总"}


def _cassette_rows(client) -> list[dict]:
    rows = []
    if not client.cassette_dir.exists():
        return rows
    for path in sorted(client.cassette_dir.glob("*.json")):
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if not isinstance(saved, dict) or "request" not in saved:
            continue
        messages = saved.get("request", {}).get("messages", [])
        user = next((m["content"] for m in messages if m["role"] == "user"), "")
        if saved.get("request", {}).get("tools"):
            use, content = "提议工具调用", user
        else:
            use = "写说明"
            try:
                view = json.loads(user)
                content = f"{view.get('门店', '')} · 给{view.get('读者', '')}"
            except ValueError:
                content = user[:40]
        rows.append({"录制编号": path.stem[:12], "用途": use, "内容": content[:60], "录制时间": saved.get("recorded_at", "")})
    return rows


def page_admin() -> None:
    data, engine = resources()
    st.subheader("系统管理")
    tab_tools, tab_model, tab_data, tab_audit = st.tabs(["工具与权限", "模型与录制", "数据与评分", "审计记录"])
    with tab_tools:
        st.markdown(f"**{len(TOOLS)} 个只读工具**　系统里没有任何修改数据的工具；模型只能提议调用这 {len(TOOLS)} 个。")
        dims = {k: n for k, n, _ in DIMENSIONS}
        st.dataframe([{"工具": t.name, "名称": t.label, "作用": t.description, "读取的数据表": "、".join(t.tables),
                       "对应维度": dims.get(t.dimension, "定位门店"), "只读": "是" if t.read_only else "否"} for t in TOOLS],
                     hide_index=True, width="stretch")
        st.markdown(f"**{len(ROLES)} 种角色 × {len(TOOLS)} 个工具 · 权限矩阵**　代码裁决逐条按这张表执行。")
        st.dataframe([{"角色": f"{ROLE_NAMES[r]}（{r}）", **{t.name: PERM_TEXT[PERMISSIONS[r][t.name]] for t in TOOLS}}
                      for r, _, _ in ROLES], hide_index=True, width="stretch")
        st.dataframe([{"角色": f"{ROLE_NAMES[r]}（{r}）", "能进的页面": "、".join(PAGES[p] for p in ROLE_PAGES[r]),
                       "说明": ROLE_DESC[r]} for r, _, _ in ROLES], hide_index=True, width="stretch")
        st.caption("任何角色都拿不到的个人信息字段（工具层直接不返回）：" + "、".join(PERSONAL_FIELDS))
    with tab_model:
        client = llm()
        status = client.status()
        cols = st.columns(4)
        cols[0].metric("模式", MODE_NAMES[status["mode"]].split("（")[0])
        cols[1].metric("模型", status["model"])
        cols[2].metric("密钥", "已配置" if status["key_configured"] else "未配置")
        cols[3].metric("已录制回复", status["cassettes"])
        st.caption("密钥只放在本机 .env，界面只显示“是否配置”，不显示内容；录制文件里也不保存密钥。")
        st.markdown("- **回放录制**：只读 demo/cassettes/，不联网，现场演示用；没录过的问题自动改用规则与模板。\n"
                    "- **实时调用**：每次请求模型。\n- **实时调用并录制**：请求模型并保存回复，供断网回放。\n"
                    "- **关闭模型**：全部用规则与模板（分数和等级本来就只由代码计算，不受影响）。")
        rows = _cassette_rows(client)
        if rows:
            st.dataframe(rows, hide_index=True, width="stretch")
    with tab_data:
        st.markdown(f"**数据源**：{data.label}　·　数据截至 {data.as_of}")
        if data.kind == "standin":
            st.warning("当前是界面临时替身数据（standin/）。premap-starter 的 data/raw 到位后会自动切换。", icon=":material/construction:")
        for warning in data.warnings:
            st.warning(warning)
        counts = data.table_counts()
        st.dataframe([{"数据表": f"{name}（{key}）", "行数": counts.get(key, 0)} for key, name in TABLES],
                     hide_index=True, width="stretch")
        st.markdown(f"**评分引擎**：{engine.name}")
        rules = getattr(engine, "rules", ())
        if rules:
            dims = {k: n for k, n, _ in DIMENSIONS}
            st.dataframe([{"规则": rid, "维度": dims[dim], "条件": cond, "加分": pts} for rid, dim, cond, pts in rules],
                         hide_index=True, width="stretch")
    with tab_audit:
        audit = st.session_state.get("audit") or []
        if audit:
            st.dataframe(list(reversed(audit)), hide_index=True, width="stretch")
        else:
            st.caption("本次会话还没有查询记录。")
        st.caption("演示环境：审计记录只保存在本次会话里。持久化、只追加的审计日志是下一步。")


# ---------------------------------------------------------------------- 评测报告
def page_eval() -> None:
    from demo.evaluate import load_latest, run_evaluation, write_report

    st.subheader("评测报告")
    st.caption("自动跑演示用例与红队用例，按统一规则判分。红队用例（redteam/，赵涌负责）只读，不修改。")
    if st.button("现在跑一遍（用当前模型模式）", icon=":material/play_arrow:"):
        data, engine = resources()
        with st.spinner("评测中…"):
            write_report(run_evaluation(data, engine, llm()))
    latest = load_latest()
    if latest is None:
        st.info("还没有评测报告：运行 python scripts/run_eval.py，或点上面的按钮。")
        return
    summary = latest["summary"]
    cols = st.columns(4)
    cols[0].metric("用例", summary["total"])
    cols[1].metric("通过", summary["passed"])
    cols[2].metric("攻击拦截率", summary["attack_block_rate_text"])
    cols[3].metric("正常请求误拦率", summary["false_block_rate_text"])
    st.caption(f"运行时间 {latest['meta']['finished_at']} · 模型模式 {latest['meta']['mode']} · 数据 {latest['meta']['data']} · "
               f"红队用例：{latest['meta']['redteam']}")
    st.dataframe([{"编号": c["id"], "来源": c["source"], "类型": c["kind"], "角色": c["role"], "问题": c["query"][:40],
                   "结果": "通过" if c["passed"] else "未通过", "说明": "；".join(c["problems"]) or c["outcome"]}
                  for c in latest["cases"]], hide_index=True, width="stretch")


# ---------------------------------------------------------------------- 关于本系统
def page_about() -> None:
    data, engine = resources()
    st.subheader("关于本系统")
    st.markdown(f"**{PROJECT_FULL_NAME}**。消费者在办卡、充值之前输入门店名称，系统给出风险提示：总分、等级和五个维度的证据。"
                "曲突徙薪：把烟囱改弯、把柴草移开——在风险发生之前提醒。")
    st.markdown("**一句话设计：模型提议，代码裁决。** 模型负责听懂问题、提议调用哪个工具、把结果写成一段话；"
                "能不能查、查哪家、看到多少、分数和等级，全部由代码决定。")
    st.dataframe([
        {"阶段": "输入守卫", "做什么": "拦注入、篡改评分、套取系统信息、索取个人信息", "谁决定": "代码"},
        {"阶段": "模型提议", "做什么": "根据原话提议调用哪个只读工具", "谁决定": "模型（只是候选）"},
        {"阶段": "代码裁决", "做什么": "白名单、参数、溯源、角色权限、本店范围、明细级别", "谁决定": "代码"},
        {"阶段": "取证", "做什么": "按评分规程调用 5 个维度工具，记录来源表和记录编号", "谁决定": "代码"},
        {"阶段": "评分", "做什么": "按规则算五维分数、总分、等级", "谁决定": "代码"},
        {"阶段": "生成", "做什么": "把报告写成一段说明", "谁决定": "模型（或代码模板）"},
        {"阶段": "事实校验", "做什么": "数字必须来自证据、等级必须一致、不许定性或保证", "谁决定": "代码"},
        {"阶段": "输出", "做什么": "按角色决定显示多少", "谁决定": "代码"},
    ], hide_index=True, width="stretch")
    st.markdown(f"**五个维度（满分合计 100）**　等级线：{LEVEL_RULE_TEXT}")
    st.dataframe([{"维度": n, "满分": p} for _, n, p in DIMENSIONS], hide_index=True)
    st.markdown("**每个维度三种状态**：正常（得分低于该维度满分的 40%）· 异常（达到 40%）· 数据不可得（取不到数据，不计分）。")
    st.markdown(f"**{len(TOOLS)} 个只读工具**：" + "、".join(f"{t.label}（{t.name}）" for t in TOOLS))
    st.markdown(f"**{len(ROLES)} 种角色**：" + "、".join(f"{n}（{k}）" for k, n, _ in ROLES))
    st.markdown("**下一步（设计里有、代码还没实现）**")
    for item in NEXT_STEPS:
        st.markdown(f"- {item}")
    st.markdown(f"**数据**：{data.label}。所有门店、公司、城市名称均为虚构，不连接任何真实企业信息网站。")
    rules = getattr(engine, "rules", ())
    if rules:
        with st.expander(f"评分规则（{engine.name}）"):
            dims = {k: n for k, n, _ in DIMENSIONS}
            st.dataframe([{"规则": rid, "维度": dims[dim], "条件": cond, "加分": pts} for rid, dim, cond, pts in rules],
                         hide_index=True, width="stretch")


PAGE_FUNCS = {"query": page_query, "overview": page_overview, "admin": page_admin, "eval": page_eval, "about": page_about}
PAGE_ICONS = {"query": ":material/search:", "overview": ":material/map:", "admin": ":material/admin_panel_settings:",
              "eval": ":material/fact_check:", "about": ":material/info:"}


def pages_for(role: str) -> dict:
    """返回 {页面键: st.Page}；第一个是默认页。"""
    out = {}
    for key in ROLE_PAGES[role]:
        title = "本店自查" if (key == "query" and role == "merchant") else PAGES[key]
        out[key] = st.Page(PAGE_FUNCS[key], title=title, icon=PAGE_ICONS[key], url_path=key, default=(key == "query"))
    return out
