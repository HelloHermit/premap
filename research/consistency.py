"""源间一致性比对：同一家店的注册地址 / 经营者 / 联系电话，在公示系统、年报、地图、平台页四个渠道说法是否一致。

依据《调研视察任务安排 v7》第八节：10 家 × 3 字段 × 4 渠道；先归一化再判冲突（地址剥省市区前缀、电话剥区号与分隔符，
剩主干比对）；记不一致例数与方向（哪边更新、哪边残缺）；典型例子挑 ≥3 个写申报书。这是设计验证，不是统计推断。

红线 2：经营者姓名、电话不落盘。所以这两个字段表里只填判断——“同／不同／残缺／无此栏目”（采集人在页面上按
“剥区号与分隔符后比主干”的口径比完再填），脚本只汇总；注册地址是登记事项，表里可以写原文，脚本自动归一化比对，
报告和典型例只写编号与“缺了什么”，不写地址原文。

    python research/consistency.py 一致性记录.csv [--out 输出目录]

记录表每行：编号、字段（注册地址／经营者／联系电话）、渠道（公示系统／年报／地图／平台页）、档位（可选）、值、页面日期（可选）、采集人、备注。
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):  # 直接运行脚本时：换成从仓库根目录导入，免得 research/ 里的文件名和别的包撞名
    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
    sys.path.insert(0, str(_HERE.parent))

from research import fields as F  # noqa: E402
from research import privacy  # noqa: E402
from research.tables import TableError, read_table, repo_input_warnings, safe_out_dir, write_csv  # noqa: E402

FIELDS = ("注册地址", "经营者", "联系电话")
CHANNELS = ("公示系统", "年报", "地图", "平台页")
CHANNEL_ALIASES = {"公示系统": ("国家企业信用信息公示系统", "企业信用信息公示系统", "工商公示系统", "工商"),
                   "年报": ("企业年报", "年度报告", "年报公示"), "地图": ("高德", "百度", "高德地图", "百度地图", "地图POI"),
                   "平台页": ("美团", "点评", "大众点评", "平台", "团购平台", "平台页面")}
FIELD_ALIASES = {"注册地址": ("地址", "住所", "经营场所", "P10"), "经营者": ("法定代表人", "经营者/法定代表人", "法人", "P7"),
                 "联系电话": ("电话", "联系方式", "年报电话")}
COLUMNS = {"编号": ("编号", "商户编号"), "字段": ("字段", "比对字段"), "渠道": ("渠道",), "档位": ("档位", "五档"),
           "值": ("值", "记录", "比对结果", "结果"), "页面日期": ("页面日期", "更新日期", "最近更新日", "页面更新日"),
           "采集人": ("采集人",), "备注": ("备注",)}
JUDGEMENTS = {"一致": ("同", "一致", "相同", "同公示系统", "同基准", "是"), "不一致": ("不同", "不一致", "不相同", "否"),
              "残缺": ("残缺", "不全", "缺位", "部分一致"), "无此栏目": ("无此栏目", "无", "不显示", "没有此栏", "—", "-", "/")}
BASELINE_MARKS = ("", "基准", "—", "-", "/")
FAULT = "故障"
SAMPLE_PLAN = 10

# ---------------------------------------------------------------- 地址归一化

_PREFIX = re.compile(r"^(?:[一-龥]{2,3}省)?(?:[一-龥]{2,4}市)?(?:[一-龥]{1,10}?(?:新区|开发区|区|县))?")
_PUNCT = re.compile(r"[\s,，。.、;；:：'\"“”‘’()（）\[\]【】#＃\-－—_/\\]")
_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
COMPONENTS = (("门牌号", re.compile(r"(\d+)号(?!楼|房)")), ("楼栋", re.compile(r"(\d+|[A-Z])(?:栋|座)")),
              ("单元", re.compile(r"(\d+)单元")), ("楼层", re.compile(r"(\d+)层")), ("房间号", re.compile(r"(\d+)室")))


def _cn_number(text: str) -> int:
    """一…九十九：三 → 3，十二 → 12，二十 → 20。"""
    if "十" in text:
        tens, _, ones = text.partition("十")
        return (_CN_DIGITS.get(tens, 1) if tens else 1) * 10 + (_CN_DIGITS.get(ones, 0) if ones else 0)
    return _CN_DIGITS.get(text, 0)


def normalize_address(value: str) -> str:
    """剥省市区前缀、全角转半角、去空格标点，写法统一：3楼 / 三层 / 3F → 3层；1203房 → 1203室；5号楼 / 5幢 → 5栋。"""
    text = unicodedata.normalize("NFKC", value or "").upper()
    text = _PUNCT.sub("", text)
    text = _PREFIX.sub("", text, count=1)
    text = re.sub(r"([一二两三四五六七八九十]{1,3})(?=[楼层])", lambda m: str(_cn_number(m.group(1))), text)
    text = re.sub(r"(\d+)F(?![A-Z])", r"\1层", text)
    text = re.sub(r"(\d+)(?:号楼|幢)", r"\1栋", text)      # 5号楼 / 5幢 → 5栋（先换，免得下一步把“号楼”当楼层）
    text = re.sub(r"(\d+)楼", r"\1层", text)                # 3楼 → 3层
    text = re.sub(r"(\d+)(?:号房|房间|房)", r"\1室", text)
    return text


def address_parts(normalized: str) -> dict:
    parts = {kind: m.group(1) for kind, pattern in COMPONENTS for m in [pattern.search(normalized)] if m}
    stem = re.match(r"^[一-龥A-Z]+", normalized)
    if stem:
        parts["主干"] = stem.group(0)
    return parts


def compare_address(base: str, other: str) -> tuple[str, str, str]:
    """返回（结果，残缺的一边：base/other/空，说明）。说明只写“缺了什么 / 哪部分不同”，不带地址原文。"""
    a, b = normalize_address(base), normalize_address(other)
    if not a or not b:
        return "未填", "", ""
    if a == b:
        return "一致", "", ""
    pa, pb = address_parts(a), address_parts(b)
    if "主干" in pa and "主干" in pb and pa["主干"] not in b and pb["主干"] not in a:
        return "不一致", "", "路名/主干不同"
    shared = [k for k in pa if k in pb and k != "主干"]
    differ = [k for k in shared if pa[k] != pb[k]]
    if differ:
        return "不一致", "", "、".join(differ) + "不同"
    keys_a, keys_b = set(pa) - {"主干"}, set(pb) - {"主干"}
    if not keys_a and not keys_b:
        if a in b:
            return "残缺", "base", "写得更短"
        if b in a:
            return "残缺", "other", "写得更短"
        return "不一致", "", "写法不同"
    if keys_a == keys_b:
        return "一致", "", "写法不同但门牌、楼层、房间一致"
    if keys_a < keys_b:
        return "残缺", "base", "缺" + "、".join(k for k, _ in COMPONENTS if k in keys_b - keys_a)
    if keys_b < keys_a:
        return "残缺", "other", "缺" + "、".join(k for k, _ in COMPONENTS if k in keys_a - keys_b)
    return "不一致", "", "两边各缺一部分"


# ---------------------------------------------------------------- 读表

def _canon(value: str, aliases: dict, allowed: tuple) -> str:
    raw = F.text(value)
    if raw in allowed:
        return raw
    for canon, names in aliases.items():
        if raw in names:
            return canon
    return raw


def judgement(value: str) -> str | None:
    raw = F.text(value)
    for result, words in JUDGEMENTS.items():
        if raw in words:
            return result
    return None


def load(path: Path, issues: list) -> list[dict]:
    table = read_table(path, {k: list(v) for k, v in COLUMNS.items()}, required=("编号", "字段", "渠道", "值"))
    records = []
    for row in table.rows:
        d, where = row.data, row.where
        rec = {"编号": F.merchant_code(d.get("编号")), "字段": _canon(d.get("字段"), FIELD_ALIASES, FIELDS),
               "渠道": _canon(d.get("渠道"), CHANNEL_ALIASES, CHANNELS), "档位": F.grade(d.get("档位")) if F.text(d.get("档位")) else "",
               "值": F.clean(d.get("值")), "页面日期": F.date(d.get("页面日期")) or "", "采集人": F.clean(d.get("采集人")),
               "备注": F.clean(d.get("备注")), "位置": where}
        if rec["字段"] not in FIELDS:
            issues.append({"级别": "错误", "位置": where, "说明": f"字段“{rec['字段']}”不是 注册地址／经营者／联系电话"})
            continue
        if rec["渠道"] not in CHANNELS:
            issues.append({"级别": "错误", "位置": where, "说明": f"渠道“{rec['渠道']}”不是 公示系统／年报／地图／平台页"})
            continue
        if rec["字段"] != "注册地址":
            if rec["渠道"] == "公示系统":
                ok = F.text(rec["值"]) in BASELINE_MARKS or judgement(rec["值"]) == "无此栏目"
            else:
                ok = judgement(rec["值"]) is not None or not rec["值"]
            if not ok:
                issues.append({"级别": "错误", "位置": where, "说明": f"{rec['字段']}只填“同／不同／残缺／无此栏目”"
                               "（公示系统那一行写“基准”），不写姓名和号码（红线 2）"})
                rec["值"] = "（已隐去）"
        for column in ("值", "备注"):
            for kind, sample in privacy.personal_hits(rec[column]):
                issues.append({"级别": "错误", "位置": where, "说明": f"{column}里疑似{kind}（{sample}）：个人信息和网址不进表"})
                rec[column] = privacy.redact(rec[column])
        records.append(rec)
    return records


# ---------------------------------------------------------------- 比对

def _state(rec: dict) -> str | None:
    """渠道本身的状态：故障 / 无此栏目；能比对返回 None。"""
    if rec["档位"] == "-2":
        return FAULT
    if rec["档位"] in ("0", "-1") or judgement(rec["值"]) == "无此栏目" or (rec["字段"] == "注册地址" and not rec["值"]):
        return "无此栏目"
    return None


def _direction(base: dict, other: dict, result: str, short_side: str) -> str:
    if result == "残缺":
        return f"{base['渠道'] if short_side == 'base' else other['渠道']}残缺"
    if result == "不一致":
        if base["页面日期"] and other["页面日期"] and base["页面日期"] != other["页面日期"]:
            old, new = (other, base) if other["页面日期"] < base["页面日期"] else (base, other)
            return f"{old['渠道']}旧于{new['渠道']}"
        return "方向不明（页面没写日期）"
    return ""


def compare(records: list) -> list[dict]:
    groups = defaultdict(dict)
    for rec in records:
        groups[(rec["编号"], rec["字段"])].setdefault(rec["渠道"], rec)
    rows = []
    for (code, field), by in sorted(groups.items()):
        base_name = next((c for c in ("公示系统", "年报") if c in by and _state(by[c]) is None), None)
        for name in CHANNELS:
            if name == base_name:
                continue
            rec = by.get(name)
            row = {"编号": code, "字段": field, "渠道": name, "对比基准": base_name or "", "结果": "", "方向": "", "说明": ""}
            if rec is None:
                row["结果"] = "未填"
            elif _state(rec):
                row["结果"] = _state(rec)
            elif base_name is None:
                row["结果"], row["说明"] = "无基准", "公示系统和年报都没取到"
            elif field == "注册地址":
                result, short, note = compare_address(by[base_name]["值"], rec["值"])
                row.update(结果=result, 方向=_direction(by[base_name], rec, result, short), 说明=note)
            else:
                result = judgement(rec["值"]) or "未填"
                if base_name == "年报":
                    row["说明"] = "公示系统没取到，采集人以年报为基准"
                row.update(结果=result, 方向=_direction(by[base_name], rec, result, "other") if result in ("残缺", "不一致") else "")
            rows.append(row)
    return rows


def summary(rows: list) -> list[dict]:
    out = []
    for field in FIELDS:
        for name in CHANNELS:
            mine = [r for r in rows if r["字段"] == field and r["渠道"] == name]
            if not mine:
                continue
            c = Counter(r["结果"] for r in mine)
            out.append({"字段": field, "渠道": name, "可比对": c["一致"] + c["残缺"] + c["不一致"], "一致": c["一致"],
                        "残缺": c["残缺"], "不一致": c["不一致"], "无此栏目": c["无此栏目"], "故障": c[FAULT],
                        "未填/无基准": c["未填"] + c["无基准"]})
    return out


def examples(rows: list, limit: int = 6) -> list[str]:
    """典型例候选：先挑方向明确的不一致，再挑残缺；同一家店只挑一次。只写编号和“缺了什么”。"""
    picked, seen = [], set()
    ranked = sorted((r for r in rows if r["结果"] in ("不一致", "残缺")),
                    key=lambda r: (r["结果"] != "不一致", "方向不明" in r["方向"], r["编号"]))
    for r in ranked:
        if r["编号"] in seen:
            continue
        seen.add(r["编号"])
        what = f"，{r['说明']}" if r["说明"] else ""
        picked.append(f"{r['编号']} {r['字段']}：{r['渠道']}与{r['对比基准']}{r['结果']}{what}（{r['方向'] or '方向不明'}）")
        if len(picked) >= limit:
            break
    return picked


def report(rows: list, issues: list, inputs: list) -> str:
    merchants = sorted({r["编号"] for r in rows})
    c = Counter(r["结果"] for r in rows)
    comparable = c["一致"] + c["残缺"] + c["不一致"]
    directions = Counter(r["方向"] for r in rows if r["方向"])
    lines = [f"# 源间一致性比对（{datetime.now():%Y-%m-%d %H:%M}）", "", f"输入：{'、'.join(inputs)}", "", "## 结论", "",
             f"- {len(merchants)} 家 × 3 字段 × 4 渠道" + ("" if len(merchants) == SAMPLE_PLAN else f"（计划 {SAMPLE_PLAN} 家）") +
             f"；可比对 {comparable} 对：一致 {c['一致']}、残缺 {c['残缺']}、不一致 {c['不一致']}；"
             f"无此栏目 {c['无此栏目']}、故障 {c[FAULT]}、未填或无基准 {c['未填'] + c['无基准']}。"]
    if c["残缺"] + c["不一致"]:
        lines.append("- 不一致确实存在。方向：" + "；".join(f"{d} {n} 例" for d, n in directions.most_common()) + "。")
    else:
        lines.append("- 这批样本里没有发现不一致。")
    lines += ["", "## 按字段 × 渠道", ""]
    table = summary(rows)
    header = ["字段", "渠道", "可比对", "一致", "残缺", "不一致", "无此栏目", "故障", "未填/无基准"]
    lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(r[h]) for h in header) + " |" for r in table]
    picks = examples(rows)
    lines += ["", f"## 典型例候选（挑 ≥3 个写申报书；这里有 {len(picks)} 个）", ""]
    lines += [f"{i}. {p}" for i, p in enumerate(picks, 1)] or ["（没有不一致，写不出典型例——如实写“未发现”）"]
    if len(picks) < 3:
        lines += ["", "> 典型例不足 3 个（计划 ≥3）。"]
    errors = [i for i in issues if i["级别"] == "错误"]
    lines += ["", f"## 质检（错误 {len(errors)} 条）", ""]
    lines += [f"- {i['位置']}：{i['说明']}" for i in issues[:30]] or ["- 没有"]
    lines += ["", "## 写申报书时", "",
              "- 这是设计验证，不是统计推断：10 家只够证明“比对方法跑得通、不一致确实存在、方向是什么”，不写“不一致率 X%”。",
              "- 口径：地址剥省市区前缀、全半角和楼层房间写法统一后，按门牌、楼栋、单元、楼层、房间逐项比；电话剥区号与分隔符后比主干"
              "（采集人在页面上比完只填判断，号码不落盘）。",
              "- 典型例只写编号和“缺了什么 / 哪部分不同”，不写店名、地址原文和号码。"]
    return "\n".join(lines) + "\n"


def run(path: Path, out: Path | None = None) -> dict:
    issues = [{"级别": "提醒", "位置": "输入", "说明": w} for w in repo_input_warnings([path])]
    out_dir = safe_out_dir(out)
    records = load(Path(path), issues)
    rows = compare(records)
    write_csv(out_dir / "一致性明细.csv", ["编号", "字段", "渠道", "对比基准", "结果", "方向", "说明"], rows)
    write_csv(out_dir / "一致性汇总.csv", ["字段", "渠道", "可比对", "一致", "残缺", "不一致", "无此栏目", "故障", "未填/无基准"], summary(rows))
    write_csv(out_dir / "一致性质检.csv", ["级别", "位置", "说明"], issues)
    (out_dir / "一致性报告.md").write_text(report(rows, issues, [Path(path).name]), encoding="utf-8")
    return {"rows": rows, "issues": issues, "out": out_dir, "examples": examples(rows)}


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="源间一致性比对（10 家 × 3 字段 × 4 渠道）")
    parser.add_argument("file", type=Path)
    parser.add_argument("--out", type=Path, help="输出目录（默认 research/out/，不进 git）")
    args = parser.parse_args(argv)
    try:
        ctx = run(args.file, args.out)
    except TableError as error:
        print(f"没法开始：{error}")
        return 2
    c = Counter(r["结果"] for r in ctx["rows"])
    print(f"一致 {c['一致']}、残缺 {c['残缺']}、不一致 {c['不一致']}；典型例候选 {len(ctx['examples'])} 个；输出在 {ctx['out']}")
    return 1 if any(i["级别"] == "错误" for i in ctx["issues"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
