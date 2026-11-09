"""金额×期限阈值实测：翻非正常关停案例里受害消费者充了多少、办了多久的卡，总结出“金额×期限”建议的区间。

依据《调研视察任务安排 v7》：
  - 术语卡“金额反推”：不是先拍“充 5000 危险”再找证据，而是从真实案例里总结规律；
  - 第十节预案：细筛登记中“金额可得”的案例 <3 例 → 阈值实测降级为“区间假设＋金额可得性说明”，写进局限；
  - 第十节注：6 例能看出“出事的都是大额长期”，但切点在 5000 还是 8000 分辨不出来——只给区间，不给切点。
所以这个脚本只做描述：逐例列出金额和卡期、给出区间，不替人定阈值。

    python research/amount_term.py 案例表.csv [候选池登记表.csv ...] [--out 输出目录]

表里认这些列：编号（案例编号）、行业、充值金额、卡期、金额来源、还原级别、备注。金额可以写 5000、约 5000 元、3000-5000、
1.2 万、5 千、3000、5000、8000（几位受害者）；卡期可以写 12 个月、1 年、年卡、季卡、三年卡、终身卡。
"""

from __future__ import annotations

import argparse
import re
import statistics
import sys
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):  # 直接运行脚本时：换成从仓库根目录导入，免得 research/ 里的文件名和别的包撞名
    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
    sys.path.insert(0, str(_HERE.parent))

from research import fields as F  # noqa: E402
from research import privacy  # noqa: E402
from research.tables import TableError, read_table, repo_input_warnings, safe_out_dir, write_csv  # noqa: E402

COLUMNS = {"编号": ("编号", "案例编号", "候选编号"), "行业": ("行业",), "金额": ("充值金额", "金额", "单笔充值", "办卡金额"),
           "卡期": ("卡期", "期限", "卡种", "有效期"), "来源": ("金额来源", "来源", "出处"), "还原级别": ("还原级别", "级别"),
           "备注": ("备注",)}
MIN_CASES = 3                 # 第十节预案：金额可得 <3 例就降级
LIFETIME = 999                # 终身卡按 999 个月记，只用于排序和分组
# 团队 Agent 现有的中危建议（src/agent_stub.py：“降额（≤1000 元）并缩短期限（≤3 个月）”），实测时拿来对照
TEAM_AMOUNT_LIMIT, TEAM_TERM_LIMIT = 1000, 3
AMOUNT_BANDS = ((0, 1000, "1000 元以下"), (1000, 3000, "1000–2999"), (3000, 5000, "3000–4999"), (5000, 10000, "5000–9999"),
                (10000, None, "1 万及以上"))
TERM_BANDS = ((0, 3, "≤3 个月"), (3, 12, "4–12 个月"), (12, 36, "13–36 个月"), (36, None, "36 个月以上 / 终身"))
_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0.5}
TERM_WORDS = (("终身", LIFETIME), ("永久", LIFETIME), ("不限期", LIFETIME), ("半年", 6), ("年卡", 12), ("季卡", 3), ("月卡", 1))


def parse_amount(value: str) -> list[float]:
    """金额原文 → 金额列表（元）；区间给两端，几位受害者给几个数；没有数字返回 []。"""
    text = unicodedata.normalize("NFKC", value or "").replace(",", "").replace("，", "")
    text = re.sub(r"([一二两三四五六七八九十])\s*([万千])", lambda m: f"{_CN[m.group(1)]:g}{m.group(2)}", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*万", lambda m: str(float(m.group(1)) * 10000), text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*千", lambda m: str(float(m.group(1)) * 1000), text)
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text) if float(x) >= 10]


def _cn_count(text: str) -> float | None:
    if not text:
        return None
    if text.isdigit():
        return float(text)
    if "十" in text and len(text) > 1:
        tens, _, ones = text.partition("十")
        return (_CN.get(tens, 1) if tens else 1) * 10 + (_CN.get(ones, 0) if ones else 0)
    return _CN.get(text)


def parse_term(value: str) -> list[float]:
    """卡期原文 → 月数列表；终身卡记 999；次卡、写不清的返回 []。"""
    text = unicodedata.normalize("NFKC", value or "")
    months = []
    for word, number in TERM_WORDS:
        if word in text and not re.search(r"[\d一二两三四五六七八九十]\s*" + word, text):
            months.append(number)
            text = text.replace(word, " ")
    for count, unit in re.findall(r"(\d+(?:\.\d+)?|[一二两三四五六七八九十半]+)\s*(个月|月|年)", text):
        number = _cn_count(count) if not re.fullmatch(r"\d+(?:\.\d+)?", count) else float(count)
        if number:
            months.append(number * 12 if unit == "年" else number)
    for count, unit in re.findall(r"(\d+|[一二两三四五六七八九十]+)\s*(年|季|月)卡", text):
        number = _cn_count(count)
        if number:
            months.append(number * {"年": 12, "季": 3, "月": 1}[unit])
    return sorted(set(months))


def amount_band(value: float) -> str:
    """金额分组：下限含、上限不含（1000 元算“1000–2999”）。"""
    return next(label for low, high, label in AMOUNT_BANDS if value >= low and (high is None or value < high))


def term_band(months: float) -> str:
    """卡期分组：上限含（3 个月算“≤3 个月”，12 个月算“4–12 个月”）。"""
    return next(label for low, high, label in TERM_BANDS if months > low and (high is None or months <= high))


def _fmt_money(values: list) -> str:
    if not values:
        return "不可得"
    low, high = min(values), max(values)
    return f"{low:,.0f} 元" if low == high else f"{low:,.0f}–{high:,.0f} 元"


def _fmt_term(values: list) -> str:
    if not values:
        return "不可得"
    words = ["终身" if v >= LIFETIME else f"{v:g} 个月" for v in (min(values), max(values))]
    return words[0] if words[0] == words[1] else f"{words[0]}–{words[1]}"


def load(paths: list, issues: list) -> list[dict]:
    cases = []
    for path in paths:
        table = read_table(Path(path), {k: list(v) for k, v in COLUMNS.items()}, required=("编号",))
        if "金额" not in table.mapping:
            issues.append({"级别": "提醒", "位置": table.path.name, "说明": "表里没有“充值金额”列"})
        for row in table.rows:
            d = row.data
            case = {"编号": F.clean(d.get("编号")), "行业": F.clean(d.get("行业")), "金额原文": F.clean(d.get("金额")),
                    "卡期原文": F.clean(d.get("卡期")), "来源": F.clean(d.get("来源")), "还原级别": F.clean(d.get("还原级别")),
                    "位置": row.where}
            for column in ("金额原文", "卡期原文", "来源"):
                for kind, sample in privacy.personal_hits(case[column]):
                    issues.append({"级别": "错误", "位置": row.where,
                                   "说明": f"{column}里疑似{kind}（{sample}）：引用报道只摘事实，标媒体名和日期，不贴链接（红线 5）"})
                    case[column] = privacy.redact(case[column])
            case["金额"], case["卡期"] = parse_amount(case["金额原文"]), parse_term(case["卡期原文"])
            if case["金额原文"] and not case["金额"]:
                issues.append({"级别": "提醒", "位置": row.where, "说明": f"金额“{case['金额原文']}”认不出数字，按不可得算"})
            if case["卡期原文"] and not case["卡期"]:
                issues.append({"级别": "提醒", "位置": row.where, "说明": f"卡期“{case['卡期原文']}”认不出（次卡没有期限），按不可得算"})
            cases.append(case)
    seen = Counter(c["编号"] for c in cases)
    issues += [{"级别": "提醒", "位置": "合计", "说明": f"案例 {code} 出现了 {n} 次，只按第一次算"} for code, n in seen.items() if n > 1]
    first = {}
    for case in cases:
        first.setdefault(case["编号"], case)
    return list(first.values())


def analyse(cases: list) -> dict:
    amounts = [c for c in cases if c["金额"]]
    terms = [c for c in cases if c["卡期"]]
    both = [c for c in cases if c["金额"] and c["卡期"]]
    result = {"cases": len(cases), "amount_known": len(amounts), "term_known": len(terms), "both_known": len(both),
              "downgrade": len(amounts) < MIN_CASES}
    if amounts:
        mids = [(min(c["金额"]) + max(c["金额"])) / 2 for c in amounts]
        result.update(amount_low=min(min(c["金额"]) for c in amounts), amount_high=max(max(c["金额"]) for c in amounts),
                      amount_median=statistics.median(mids),
                      at_or_below_team=sum(1 for c in amounts if min(c["金额"]) <= TEAM_AMOUNT_LIMIT))
    if terms:
        result.update(term_low=min(min(c["卡期"]) for c in terms), term_high=max(max(c["卡期"]) for c in terms),
                      lifetime=sum(1 for c in terms if max(c["卡期"]) >= LIFETIME),
                      term_at_or_below_team=sum(1 for c in terms if min(c["卡期"]) <= TEAM_TERM_LIMIT))
    grid = Counter()
    for c in both:
        grid[(amount_band(min(c["金额"])), term_band(min(c["卡期"])))] += 1
    result["grid"] = grid
    return result


def hypothesis(a: dict) -> str:
    if a["downgrade"]:
        return (f"金额可得的案例只有 {a['amount_known']} 例（不足 {MIN_CASES} 例），撑不起实测：按预案降级为“区间假设＋金额可得性说明”，"
                "写进局限——说明哪些案例金额查不到、为什么（报道不写金额、判决书不公开等）。")
    term = ""
    if a.get("term_known"):
        term = f"，卡期 {_fmt_term([a['term_low'], a['term_high']])}" + (f"（其中终身卡 {a['lifetime']} 例）" if a.get("lifetime") else "")
    return (f"在 {a['amount_known']} 例金额可得的非正常关停案例中，受害消费者单笔充值 {_fmt_money([a['amount_low'], a['amount_high']])}"
            f"（区间中点的中位数约 {a['amount_median']:,.0f} 元）{term}。样本只够给出区间，切点具体在哪里分辨不出来。")


def report(cases: list, a: dict, issues: list, inputs: list) -> str:
    lines = [f"# 金额×期限阈值实测（{datetime.now():%Y-%m-%d %H:%M}）", "", f"输入：{'、'.join(inputs)}", "", "## 结论", "",
             f"- 案例 {a['cases']} 例：金额可得 {a['amount_known']} 例、卡期可得 {a['term_known']} 例、两者都可得 {a['both_known']} 例。",
             f"- {'降级' if a['downgrade'] else '区间假设'}：{hypothesis(a)}", ""]
    lines += ["## 逐例", "", "| 编号 | 行业 | 充值金额 | 卡期 | 金额来源 | 还原级别 |", "|---|---|---|---|---|---|"]
    lines += [f"| {c['编号']} | {c['行业']} | {_fmt_money(c['金额'])} | {_fmt_term(c['卡期'])} | {c['来源'] or '—'} | {c['还原级别'] or '—'} |"
              for c in cases]
    if a["both_known"]:
        lines += ["", "## 分布（只是展示分组，不是阈值）", ""]
        header = ["金额 \\ 卡期"] + [label for *_, label in TERM_BANDS]
        lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        for *_, amount_label in AMOUNT_BANDS:
            lines.append("| " + " | ".join([amount_label] + [str(a["grid"].get((amount_label, t), "")) for *_, t in TERM_BANDS]) + " |")
    if a["amount_known"]:
        lines += ["", "## 对照团队现有建议", "",
                  f"团队 Agent 对中危的建议是“降额（≤{TEAM_AMOUNT_LIMIT} 元）并缩短期限（≤{TEAM_TERM_LIMIT} 个月）”（src/agent_stub.py）。"
                  f"实测 {a['amount_known']} 例中，金额 ≤{TEAM_AMOUNT_LIMIT} 元的 {a['at_or_below_team']} 例"
                  + (f"；卡期可得的 {a['term_known']} 例中，≤{TEAM_TERM_LIMIT} 个月的 {a['term_at_or_below_team']} 例" if a["term_known"] else "")
                  + "。是否调整由张萌定。"]
    lines += ["", f"## 质检（{len(issues)} 条）", ""] + ([f"- {i['位置']}：{i['说明']}" for i in issues[:30]] or ["- 没有"])
    lines += ["", "## 写申报书时", "",
              "- 结论只写区间，不写精确切点；6 例左右的样本分辨不出 5000 还是 8000。",
              "- 引用报道只摘事实（时间／金额／状态）＋媒体名、日期；对具体商户一律写“非正常关停”。",
              "- 界面上的“金额×期限”建议表等这份区间定下来、张萌确认后再接（目前界面只写“下一步”）。"]
    return "\n".join(lines) + "\n"


def run(paths: list, out: Path | None = None) -> dict:
    issues = [{"级别": "提醒", "位置": "输入", "说明": w} for w in repo_input_warnings(paths)]
    out_dir = safe_out_dir(out)
    cases = load(paths, issues)
    a = analyse(cases)
    write_csv(out_dir / "金额卡期明细.csv", ["编号", "行业", "金额原文", "金额（元）", "卡期原文", "卡期（月）", "来源", "还原级别", "位置"],
              [dict(c, **{"金额（元）": _fmt_money(c["金额"]), "卡期（月）": _fmt_term(c["卡期"])}) for c in cases])
    (out_dir / "金额卡期报告.md").write_text(report(cases, a, issues, [Path(p).name for p in paths]), encoding="utf-8")
    return {"cases": cases, "analysis": a, "issues": issues, "out": out_dir}


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="金额×期限阈值实测：从案例反推区间（只给区间，不给切点）")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, help="输出目录（默认 research/out/，不进 git）")
    args = parser.parse_args(argv)
    try:
        ctx = run(args.files, args.out)
    except TableError as error:
        print(f"没法开始：{error}")
        return 2
    print(hypothesis(ctx["analysis"]))
    print(f"输出在 {ctx['out']}")
    return 1 if any(i["级别"] == "错误" for i in ctx["issues"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
