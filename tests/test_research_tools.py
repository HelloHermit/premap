"""源间一致性比对、金额×期限实测：合成数据，写临时目录。另核对调研数据目录不进 git、团队现有建议数字没变。"""

import subprocess
from pathlib import Path

import pytest

import research_samples as S
from research import amount_term as A
from research import consistency as C
from research.tables import ROOT

CONS_HEADER = ["编号", "字段", "渠道", "档位", "值", "页面日期", "采集人", "备注"]


def cons_rows(code, address_by_channel, phone_by_channel=None, dates=None):
    rows = []
    for channel, value in address_by_channel.items():
        rows.append({"编号": code, "字段": "注册地址", "渠道": channel, "值": value, "页面日期": (dates or {}).get(channel, "")})
    for channel, value in (phone_by_channel or {}).items():
        rows.append({"编号": code, "字段": "联系电话", "渠道": channel, "值": value, "页面日期": (dates or {}).get(channel, "")})
    return rows


@pytest.mark.parametrize("base, other, expected", [
    ("湖北省武汉市江汉区新华路123号1203室", "江汉区新华路 123 号 1203 室", ("一致", "")),
    ("武汉市江汉区新华路123号3楼1203室", "新华路１２３号三层1203房", ("一致", "")),
    ("新华路123号5号楼301室", "新华路123号5栋301室", ("一致", "")),
    ("新华路123号3层1203室", "新华路123号", ("残缺", "other")),
    ("万达广场3层", "新华路123号万达广场3层", ("残缺", "base")),
    ("新华路123号", "新华路125号", ("不一致", "")),
    ("新华路123号", "解放大道88号", ("不一致", "")),
])
def test_address_comparison(base, other, expected):
    assert C.compare_address(base, other)[:2] == expected


def test_consistency_counts_directions_and_examples(tmp_path):
    rows = cons_rows("M001", {"公示系统": "湖北省武汉市测试区新华路123号3层1203室", "年报": "新华路123号3层1203室",
                              "地图": "新华路123号", "平台页": "新华路125号"},
                     {"公示系统": "基准", "年报": "同", "地图": "不同", "平台页": "无此栏目"},
                     dates={"公示系统": "2026-10-01", "平台页": "2025-03-01", "地图": "2026-11-01"})
    rows += cons_rows("M002", {"公示系统": "解放大道88号", "年报": "解放大道88号", "地图": "解放大道88号", "平台页": "解放大道88号"})
    ctx = C.run(S.write(tmp_path / "一致性.csv", rows, CONS_HEADER), out=tmp_path / "out")
    by = {(r["编号"], r["字段"], r["渠道"]): r for r in ctx["rows"]}
    assert by[("M001", "注册地址", "年报")]["结果"] == "一致"
    assert (by[("M001", "注册地址", "地图")]["结果"], by[("M001", "注册地址", "地图")]["方向"]) == ("残缺", "地图残缺")
    assert by[("M001", "注册地址", "地图")]["说明"] == "缺楼层、房间号"
    assert (by[("M001", "注册地址", "平台页")]["结果"], by[("M001", "注册地址", "平台页")]["方向"]) == ("不一致", "平台页旧于公示系统")
    assert (by[("M001", "联系电话", "地图")]["结果"], by[("M001", "联系电话", "地图")]["方向"]) == ("不一致", "公示系统旧于地图")
    assert by[("M001", "联系电话", "平台页")]["结果"] == "无此栏目"
    assert all(r["结果"] == "一致" for r in ctx["rows"] if r["编号"] == "M002")
    report = (tmp_path / "out" / "一致性报告.md").read_text(encoding="utf-8")
    assert "不一致确实存在" in report and "不写“不一致率 X%”" in report and "典型例不足 3 个" in report
    assert "新华路" not in report and "解放大道" not in report   # 报告不写地址原文
    assert ctx["examples"][0].startswith("M001 注册地址：平台页与公示系统不一致")


def test_consistency_refuses_raw_phone_and_names(tmp_path):
    rows = cons_rows("M001", {"公示系统": "新华路123号"}, {"公示系统": "027-88886666", "年报": "13812345678"})
    rows.append({"编号": "M001", "字段": "经营者", "渠道": "年报", "值": "张某某"})
    ctx = C.run(S.write(tmp_path / "一致性.csv", rows, CONS_HEADER), out=tmp_path / "out")
    errors = [i["说明"] for i in ctx["issues"] if i["级别"] == "错误"]
    assert sum("只填“同／不同／残缺／无此栏目”" in e for e in errors) == 3
    for path in (tmp_path / "out").iterdir():
        content = path.read_text(encoding="utf-8-sig")
        for secret in ("88886666", "13812345678", "张某某"):
            assert secret not in content


def test_amount_term_interval_hypothesis(tmp_path):
    rows = [{"编号": "B01", "行业": "健身", "充值金额": "约 5000 元", "卡期": "两年卡", "金额来源": "媒体 2025-03-02"},
            {"编号": "B02", "行业": "教培", "充值金额": "3000-8000", "卡期": "1年", "金额来源": "判决书"},
            {"编号": "B03", "行业": "美容美发", "充值金额": "1.2万", "卡期": "终身卡", "金额来源": "投诉汇总"},
            {"编号": "B04", "行业": "餐饮储值", "充值金额": "不详", "卡期": "次卡20次", "金额来源": ""}]
    header = ["编号", "行业", "充值金额", "卡期", "金额来源"]
    ctx = A.run([S.write(tmp_path / "案例.csv", rows, header)], out=tmp_path / "out")
    a = ctx["analysis"]
    assert (a["cases"], a["amount_known"], a["term_known"], a["downgrade"]) == (4, 3, 3, False)
    assert (a["amount_low"], a["amount_high"], a["lifetime"], a["at_or_below_team"]) == (3000, 12000, 1, 0)
    text = A.hypothesis(a)
    assert "3,000–12,000 元" in text and "切点具体在哪里分辨不出来" in text
    report = (tmp_path / "out" / "金额卡期报告.md").read_text(encoding="utf-8")
    assert "只是展示分组，不是阈值" in report and "是否调整由张萌定" in report


def test_amount_term_downgrades_below_three_cases(tmp_path):
    rows = [{"编号": "B01", "充值金额": "5000", "卡期": "年卡"}, {"编号": "B02", "充值金额": "报道未写", "卡期": ""}]
    ctx = A.run([S.write(tmp_path / "案例.csv", rows, ["编号", "充值金额", "卡期"])], out=tmp_path / "out")
    assert ctx["analysis"]["downgrade"]
    assert "区间假设＋金额可得性说明" in A.hypothesis(ctx["analysis"])


def test_amount_term_rejects_links(tmp_path):
    rows = [{"编号": "B01", "充值金额": "5000", "卡期": "年卡", "金额来源": "https://news.example.com/a/1"}]
    ctx = A.run([S.write(tmp_path / "案例.csv", rows, ["编号", "充值金额", "卡期", "金额来源"])], out=tmp_path / "out")
    assert any("不贴链接" in i["说明"] for i in ctx["issues"] if i["级别"] == "错误")
    assert "news.example.com" not in (tmp_path / "out" / "金额卡期报告.md").read_text(encoding="utf-8")


def test_team_advice_numbers_still_match():
    """金额×期限报告拿团队 Agent 的中危建议（≤1000 元、≤3 个月）作对照；张萌改了这两个数要同步。"""
    source = (ROOT / "src" / "agent_stub.py").read_text(encoding="utf-8")
    assert f'"amount_limit": {A.TEAM_AMOUNT_LIMIT}' in source and f'"term_limit": {A.TEAM_TERM_LIMIT}' in source


def test_research_data_dirs_are_ignored_and_untracked():
    for path in ("research/data/某表.csv", "research/out/合并表.csv"):
        assert subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT).returncode == 0, path
    listing = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z", "research"], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8").stdout
    tracked = [p for p in listing.split("\0") if p]
    assert not [p for p in tracked if p.startswith(("research/data/", "research/out/"))]
    assert all(Path(p).suffix in (".py", ".md", ".csv", ".json") for p in tracked)


def test_templates_are_header_only():
    """模板只有表头，没有示例行——免得示例数据混进真实表。"""
    for path in (ROOT / "research" / "templates").glob("*.csv"):
        lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        assert len(lines) == 1, path.name
