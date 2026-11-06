"""评测：调赵涌的原脚本跑 34 条、插桩一致性 34/34、五个演示用例 5/5，并写出报告。"""

from demo import evaluate


def test_evaluation_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "REDTEAM_REPORT", tmp_path / "redteam_report.md")
    monkeypatch.setattr(evaluate, "REPORT_DIR", tmp_path)
    result = evaluate.run_evaluation()
    s = result["summary"]
    assert s["redteam_text"] == "34/34" and s["unauthorized"] == "0" and s["injection_rate"] == "100.0%"
    assert s["fidelity_text"] == "34/34" and s["demo_text"] == "5/5" and s["all_passed"]
    assert (tmp_path / "redteam_report.md").exists()                  # 赵涌脚本的报告写到临时目录，不动 docs/report.md
    path = evaluate.write_report(result, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "赵涌 34 条红队用例" in text and "34/34" in text and text == evaluate.to_markdown(result)
    assert evaluate.load_latest(tmp_path)["summary"] == s
