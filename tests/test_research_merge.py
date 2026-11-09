"""合表脚本：合并、去重、冲突交人裁决、缺行、红线检查、试点对照、脱敏版。全部用合成数据，写临时目录。"""

import json
from pathlib import Path

import pytest

import research_samples as S
from research import fields as F
from research import merge_tables as M
from research.tables import ROOT, TableError, inside_repo_unignored


def run(tmp_path, files, **kw):
    return M.run([Path(f) for f in files], out=tmp_path / "out", **kw)


def issues(ctx, level=None):
    return [i for i in ctx["issues"] if level is None or i.level == level]


def messages(ctx, level=None):
    return " | ".join(i.message for i in issues(ctx, level))


def test_field_registry_matches_plan():
    assert len(F.FIELDS) == 30
    assert [sum(1 for f in F.FIELDS if f.layer == layer) for layer in F.LAYERS] == [17, 7, 6]
    assert set(F.GRADES) == {"1", "0.5", "0", "-1", "-2"}
    assert {g for g, _ in F.REASONS.values()} == {"0.5", "0", "-1", "-2"}


def test_credit_code_check():
    code = S.credit_code(7)
    assert F.credit_code_problem(code) == ""
    wrong = code[:-1] + ("0" if code[-1] != "0" else "1")
    assert "校验位" in F.credit_code_problem(wrong)
    assert "18 位" in F.credit_code_problem(code[:-1])
    assert "字符" in F.credit_code_problem("O" + code[1:])


def test_clean_merge_counts_by_form(tmp_path):
    rows = S.merchant_rows("M001", "个体户") + S.merchant_rows("M002", "有限公司")
    ctx = run(tmp_path, [S.write(tmp_path / "甲.csv", rows)])
    assert issues(ctx, M.ERROR) == []
    counts = ctx["counts"]
    assert counts["个体户"]["应有行"] == 30 and counts["个体户"]["-1"] == 1 and counts["个体户"]["应采行"] == 29
    assert counts["有限公司"]["应采行"] == 30
    assert counts["合计"]["应采行"] == 59 and counts["合计"]["有效行"] == 59
    merged = S.read(tmp_path / "out" / "合并表.csv")
    assert len(merged) == 60 and {r["状态"] for r in merged} == {M.SETTLED}
    assert [r["字段"] for r in merged[:3]] == ["P1", "P2", "P3"]
    assert "能不能封存：可以" in (tmp_path / "out" / "合表报告.md").read_text(encoding="utf-8")


def test_exact_duplicates_removed_and_logged(tmp_path):
    a = S.write(tmp_path / "甲.csv", S.merchant_rows("M002", "有限公司", "甲"))
    b = S.write(tmp_path / "乙.csv", S.merchant_rows("M002", "有限公司", "乙"))
    ctx = run(tmp_path, [a, b])
    assert ctx["dup"] == 30 and not ctx["conflicts"]
    log = S.read(tmp_path / "out" / "去重记录.csv")
    assert len(log) == 30 and log[0]["保留"].startswith("甲.csv") and log[0]["去掉"].startswith("乙.csv")


def test_blank_channel_or_date_is_not_a_conflict(tmp_path):
    a = S.write(tmp_path / "甲.csv", S.change(S.merchant_rows("M001"), "P11", 渠道="", 最近更新日=""))
    b = S.write(tmp_path / "乙.csv", S.merchant_rows("M001", who="乙"))
    ctx = run(tmp_path, [a, b])
    assert not ctx["conflicts"]
    p11 = next(r for r in S.read(tmp_path / "out" / "合并表.csv") if r["字段"] == "P11")
    assert p11["渠道"] == "公示系统" and p11["最近更新日"] == "2026-10-01"


def test_conflict_goes_to_list_then_decision_applies(tmp_path):
    a = S.write(tmp_path / "甲.csv", S.merchant_rows("M002", "有限公司", "甲"))
    b = S.write(tmp_path / "乙.csv", S.change(S.merchant_rows("M002", "有限公司", "乙"), "P4", 值="注销"))
    ctx = run(tmp_path, [a, b])
    assert list(ctx["conflicts"]) == [("M002", "P4")]
    p4 = next(r for r in S.read(tmp_path / "out" / "合并表.csv") if r["字段"] == "P4")
    assert p4["状态"] == M.PENDING and p4["档位"] == "" and p4["值"] == ""   # 不替人挑
    listing = S.read(tmp_path / "out" / "冲突清单.csv")
    assert [r["值"] for r in listing] == ["存续", "注销"] and [r["版本"] for r in listing] == ["1", "2"]

    no_reason = [dict(r) for r in listing]
    no_reason[1]["裁决"] = "采用"
    ctx = run(tmp_path, [a, b], decisions=S.write(tmp_path / "裁决1.csv", no_reason, list(listing[0])))
    assert "裁决要写理由" in messages(ctx, M.ERROR) and ctx["conflicts"]

    decided = [dict(r) for r in no_reason]
    decided[1]["理由"] = "公示系统 11.15 显示已注销，以乙的截图为准"
    ctx = run(tmp_path, [a, b], decisions=S.write(tmp_path / "裁决2.csv", decided, list(listing[0])))
    assert not ctx["conflicts"] and issues(ctx, M.ERROR) == []
    p4 = next(r for r in S.read(tmp_path / "out" / "合并表.csv") if r["字段"] == "P4")
    assert (p4["状态"], p4["值"], p4["来源"]) == (M.DECIDED, "注销", "乙.csv:5")
    assert p4["裁决理由"] == "公示系统 11.15 显示已注销，以乙的截图为准"   # 中文标点原样保留


def test_recollection_supersedes_fault(tmp_path):
    a = S.write(tmp_path / "甲.csv", S.change(S.merchant_rows("M001"), "S2", 档位="-2", 缺失原因="⑦", 值="", 证据文件=""))
    ctx = run(tmp_path, [a])
    assert ctx["counts"]["合计"]["-2"] == 1 and len(ctx["faults"]) == 1
    b = S.write(tmp_path / "补采.csv", [r for r in S.merchant_rows("M001", who="乙") if r["字段"] == "S2"])
    ctx = run(tmp_path, [a, b])
    assert not ctx["conflicts"] and ctx["superseded"] == 1 and ctx["counts"]["合计"]["-2"] == 0


def test_missing_rows_and_absent_merchant(tmp_path):
    rows = [r for r in S.merchant_rows("M001") if r["字段"] != "S6"]
    roster = S.write(tmp_path / "名单.csv", [
        {"编号": "M001", "名称": "测试样例健身店001", "信用代码": S.credit_code(1), "行业": "健身", "区": "测试一区", "形态": "个体户"},
        {"编号": "M003", "名称": "测试样例健身店003", "信用代码": S.credit_code(3), "行业": "健身", "区": "测试一区", "形态": "有限公司"},
    ], ["编号", "名称", "信用代码", "行业", "区", "形态"])
    ctx = run(tmp_path, [S.write(tmp_path / "甲.csv", rows)], roster_path=roster)
    text = messages(ctx, M.ERROR)
    assert "缺行：没有 S6" in text
    assert sum("M003" in i.code for i in issues(ctx, M.ERROR)) == 1 and "30 行全缺" in text   # 整家缺只报一条
    merged = S.read(tmp_path / "out" / "合并表.csv")
    assert len(merged) == 60 and sum(r["状态"] == M.MISSING for r in merged) == 31
    assert ctx["counts"]["合计"]["未定"] == 31


def test_grade_and_reason_rules(tmp_path):
    rows = S.merchant_rows("M001")
    rows = S.change(rows, "P4", 档位="2")
    rows = S.change(rows, "S1", 档位="0.5", 缺失原因="④")
    rows = S.change(rows, "P5", 缺失原因="①")
    rows = S.change(rows, "J5", 缺失原因="")
    rows = S.change(rows, "P12", 档位="0", 缺失原因="④", 值="0")
    ctx = run(tmp_path, [S.write(tmp_path / "甲.csv", rows)])
    errors = messages(ctx, M.ERROR)
    assert "不在五档里" in errors
    assert "对应档位 0，这一行填的是 0.5" in errors
    assert "档位 1 不用填缺失原因" in errors
    assert "档位 0 必须选一个缺失原因" in errors
    assert "清白不是缺失" in messages(ctx, M.NOTE)


def test_minus_one_only_for_missing_by_form(tmp_path):
    rows = S.change(S.merchant_rows("M001", "个体户"), "P9", 档位="1", 缺失原因="", 值="0")
    rows += S.change(S.merchant_rows("M002", "有限公司"), "P16", 档位="-1", 缺失原因="⑥", 值="")
    ctx = run(tmp_path, [S.write(tmp_path / "甲.csv", rows)])
    notes = messages(ctx, M.NOTE)
    assert "个体户结构上没有这一项，P9 应填 −1" in notes
    assert "有限公司的 P16 请再确认是 0 还是 −1" in notes


def test_red_line_personal_info_is_flagged_and_never_copied(tmp_path):
    phone, person_id, link = "13812345678", "420102199001011234", "https://example.com/case/1"
    rows = S.merchant_rows("M001")
    rows = S.change(rows, "S5", 备注=f"店员电话 {phone}")
    rows = S.change(rows, "J4", 值=f"被执行人身份证 {person_id}")
    rows = S.change(rows, "S4", 备注=f"页面 {link}")
    rows = S.change(rows, "P7", 值="张某某")
    rows = S.change(rows, "S5", 值="王女士投诉退卡")
    ctx = run(tmp_path, [S.write(tmp_path / "甲.csv", rows)], pilot=True, desensitize_out=True)
    errors = messages(ctx, M.ERROR)
    for words in ("疑似手机号", "疑似身份证号", "疑似网址", "P7 只记", "S5 只记条数"):
        assert words in errors
    for path in (tmp_path / "out").iterdir():
        content = path.read_text(encoding="utf-8-sig")
        for secret in (phone, person_id, link, "张某某", "王女士"):
            assert secret not in content, f"{path.name} 里出现了 {secret}"


def test_same_credit_code_under_two_numbers(tmp_path):
    rows = S.merchant_rows("M001") + S.change(S.merchant_rows("M002"), "P1", 值=S.credit_code(1))
    ctx = run(tmp_path, [S.write(tmp_path / "甲.csv", rows)])
    assert "疑似同一主体用了两个编号" in messages(ctx, M.ERROR)


def test_output_inside_repo_is_refused(tmp_path):
    assert inside_repo_unignored(ROOT / "docs" / "x")
    assert not inside_repo_unignored(ROOT / "research" / "out" / "x")
    assert not inside_repo_unignored(tmp_path)
    with pytest.raises(TableError, match="真实调研数据不能进仓库"):
        M.run([S.write(tmp_path / "甲.csv", S.merchant_rows("M001"))], out=ROOT / "docs" / "合表输出")
    assert not (ROOT / "docs" / "合表输出").exists()


def test_xlsx_and_gbk_inputs(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(S.HEADER)
    for r in S.merchant_rows("M001"):
        sheet.append([float(r[h]) if h == "档位" else r[h] for h in S.HEADER])
    book.save(tmp_path / "甲.xlsx")
    S.write(tmp_path / "乙.csv", S.merchant_rows("M002", "有限公司", "乙"), encoding="gb18030")
    ctx = run(tmp_path, [tmp_path / "甲.xlsx", tmp_path / "乙.csv"])
    assert issues(ctx, M.ERROR) == [] and ctx["counts"]["合计"]["家数"] == 2 and ctx["counts"]["合计"]["应采行"] == 59


def test_column_map_for_final_header(tmp_path):
    renamed = {"编号": "门店代号", "字段": "字段代码", "档位": "五档结果", "缺失原因": "缺失代码"}
    header = [renamed.get(h, h) for h in S.HEADER]
    rows = [{renamed.get(k, k): v for k, v in r.items()} for r in S.merchant_rows("M001")]
    path = S.write(tmp_path / "终版.csv", rows, header)
    with pytest.raises(TableError, match="--columns"):
        from research.tables import read_table
        read_table(path)
    mapping = tmp_path / "列名.json"
    mapping.write_text(json.dumps({"编号": ["门店代号"], "字段": ["字段代码"], "档位": ["五档结果"], "缺失原因": ["缺失代码"]},
                                  ensure_ascii=False), encoding="utf-8")
    ctx = run(tmp_path, [path], columns_path=mapping)
    assert issues(ctx, M.ERROR) == [] and ctx["counts"]["合计"]["应采行"] == 29


def test_pilot_side_by_side(tmp_path):
    files = []
    for who in "甲乙丙":
        rows = S.merchant_rows("M001", who=who)
        if who == "丙":
            rows = S.change(rows, "P5", 值="2023-06-01")
        files.append(S.write(tmp_path / f"M001_{who}.csv", rows))
    ctx = run(tmp_path, files, pilot=True)
    table = S.read(tmp_path / "out" / "逐字段对照表.csv")
    assert len(table) == 30 and list(table[0])[3:6] == ["甲", "乙", "丙"]
    assert [r["字段"] for r in table if r["是否一致"] == "有分歧"] == ["P5"]
    assert ctx["pilot"] == {"split": 1, "total": 30}


def test_desensitized_copy(tmp_path):
    rows = S.change(S.merchant_rows("M001"), "J4", 档位="1", 值="民间借贷纠纷 2025-03-02 （2025）鄂0103民初1234号")
    rows = S.change(rows, "S6", 备注="和测试样例健身店001同楼")
    ctx = run(tmp_path, [S.write(tmp_path / "甲.csv", rows)], desensitize_out=True)
    assert ctx["desensitized"]["left"] == [] and issues(ctx, M.ERROR) == []
    content = (tmp_path / "out" / "合并表_脱敏版.csv").read_text(encoding="utf-8-sig")
    assert "测试样例健身店001" not in content and S.credit_code(1) not in content and "1234号" not in content
    assert "（案号已脱敏）" in content and "和M001同楼" in content


def test_roster_only_check(tmp_path):
    roster = S.write(tmp_path / "名单.csv", [
        {"编号": "M001", "名称": "测试样例甲", "信用代码": S.credit_code(1), "行业": "健身", "区": "测试一区", "形态": "个体工商户"},
        {"编号": "M002", "名称": "测试样例乙", "信用代码": S.credit_code(1), "行业": "教培", "区": "测试一区", "形态": "有限责任公司"},
        {"编号": "M003", "名称": "测试样例丙", "信用代码": "", "行业": "餐饮", "区": "测试二区", "形态": "有限责任公司分公司"},
    ], ["编号", "名称", "信用代码", "行业", "区", "形态"])
    ctx = run(tmp_path, [], roster_path=roster)
    errors = messages(ctx, M.ERROR)
    assert "重复主体" in errors and "每家都有信用代码" in errors and "分公司" in errors
    assert "缺行" not in errors
    assert any("计划 30 家" in n for n in ctx["roster_notes"])


def test_cli_exit_codes(tmp_path):
    clean = S.write(tmp_path / "甲.csv", S.merchant_rows("M001"))
    other = S.write(tmp_path / "乙.csv", S.change(S.merchant_rows("M001", who="乙"), "P4", 值="注销"))
    bad = S.write(tmp_path / "错.csv", S.change(S.merchant_rows("M001"), "P4", 档位=""))
    out = str(tmp_path / "out")
    assert M.main([str(clean), "--out", out]) == 0
    assert M.main([str(bad), "--out", out]) == 1
    assert M.main([str(clean), str(other), "--out", out]) == 0
    assert M.main([str(clean), str(other), "--out", out, "--strict"]) == 1
    assert M.main([str(tmp_path / "没有这个文件.csv"), "--out", out]) == 1
