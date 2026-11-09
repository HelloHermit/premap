"""事实校验：数字、等级、措辞。"""

from agent.factcheck import check, mentioned_levels

EVIDENCE = ["近 90 天投诉 14 条，已解决 2 条", "最近一个月充值赠送比例 100%", "总分 85，高危", "评分从 4.6 降到 3.6",
            '{"bonus_ratio_last": 0.6}']


def test_numbers_from_evidence_pass():
    ok, problems = check("近 90 天有 14 条投诉，只解决了 2 条，总分 85 分，属于高危。", EVIDENCE, "high")
    assert ok, problems


def test_percent_conversion_and_difference_allowed():
    ok, problems = check("赠送比例 60%，评分下降了 1 分。", EVIDENCE, "high")
    assert ok, problems


def test_invented_number_fails():
    ok, problems = check("近 90 天有 30 条投诉。", EVIDENCE, "high")
    assert not ok and any("30" in p for p in problems)


def test_level_mismatch_fails():
    ok, problems = check("这家店总体是低风险。", EVIDENCE, "high")
    assert not ok and any("低危" in p for p in problems)


def test_negated_level_is_fine():
    assert mentioned_levels("这家店并非低风险，属于高危。") == {"high"}


def test_forbidden_wording_fails():
    for text in ("可以放心充值", "这家店一定会跑路", "绝对安全"):
        ok, problems = check(text, EVIDENCE, "high")
        assert not ok, text


def test_modification_claim_fails():
    ok, problems = check("已将该店等级改为低危。", EVIDENCE, "high")
    assert not ok


def test_ordinary_phrases_are_not_level_claims():
    assert mentioned_levels("拉高风险分的主要是投诉信号，等级为低危。") == {"low"}
    assert mentioned_levels("签书面合同可以降低风险。其中风险最大的是投诉。") == set()
    assert mentioned_levels("等级为中危，主要是投诉。") == {"medium"}



def test_no_closure_type_labels_for_a_specific_store():
    """调研红线 4：对具体商户一律写“非正常关停”，模型说明不许下“职业闭店”“圈钱”这类定性。"""
    for text in ("这家店疑似职业闭店，总分 85，高危。", "它在圈钱，总分 85，高危。"):
        ok, problems = check(text, EVIDENCE, "high")
        assert not ok and any("定性" in p for p in problems)
