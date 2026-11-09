"""合表：把各人的 A 线采集表合成一张总表（30 家 × 30 字段 = 900 行），脚本去重，列出冲突、缺行和质检提示。

分工（《调研视察任务安排 v7》第二节）：阚槿旭——全表合并＋脚本去重；贾子倩——全表冲突裁决＋质检；张萌复核。
所以这个脚本只做机械的事：完全重复的去掉、补采的覆盖 −2；两份说法不一样的一律列进“冲突清单”，
由贾子倩选定并写理由，脚本不替人挑。

    python research/merge_tables.py 表1.csv 表2.xlsx ...  --out 输出目录
    python research/merge_tables.py ... --roster 名单.csv                 # 对照抽样名单：缺店、错店、形态
    python research/merge_tables.py ... --decisions 冲突清单_已裁决.csv     # 贾子倩裁决后重跑
    python research/merge_tables.py M001_*.csv --pilot                    # 11.10 对表会：5 份 M001 逐字段并排
    python research/merge_tables.py ... --desensitize --strict            # 11.22 封存：另出脱敏版，有未完成项就报错
    python research/merge_tables.py --roster 名单.csv                      # 只核名单（信用代码、重复主体、形态、样本口径）

输出都是 UTF-8 带 BOM 的 CSV（Excel / WPS 直接打开）和一份 合表报告.md；有“错误”时退出码为 1。
真实数据不进仓库：输出默认写到 research/out/（已被 .gitignore 挡住），指到仓库其他位置会被拒绝。
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):  # 直接运行脚本时：换成从仓库根目录导入，免得 research/ 里的文件名和别的包撞名
    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
    sys.path.insert(0, str(_HERE.parent))

from research import fields as F  # noqa: E402
from research import privacy  # noqa: E402
from research.tables import (Row, TableError, load_column_map, read_table, repo_input_warnings,  # noqa: E402
                             safe_out_dir, sha256, write_csv)

ERROR, NOTE = "错误", "提醒"
SETTLED, DECIDED, PENDING, MISSING = "已定", "已裁决", "待裁决", "缺行"
ADOPT = ("采用", "是", "√", "✓", "保留", "1")
HIDDEN = "（疑似个人信息，已隐去，请回原表改）"
ROSTER_COLUMNS = {"编号": ("编号", "商户编号", "样本编号"), "名称": ("名称", "企业名称", "店名", "门店名称", "商户名称"),
                  "信用代码": ("信用代码", "统一社会信用代码"), "行业": ("行业",), "区": ("区", "所在区", "行政区"),
                  "形态": ("形态", "注册形态", "注册类型")}
INDUSTRY_QUOTA = {"健身": 8, "教培": 8, "美容美发": 7, "餐饮储值": 7}
JUDGEMENT_SYNONYMS = {"是": "是", "否": "否", "有": "是", "无": "否", "列入": "是", "未列入": "否", "已公示": "是", "未公示": "否",
                      "一致": "一致", "不一致": "不一致", "与店名一致": "一致", "与店名不一致": "不一致"}
MERGED_HEADER = ["编号", "形态", "层", "字段", "字段名", "渠道", "档位", "缺失原因", "值", "最近更新日", "采集日", "采集人",
                 "证据文件", "备注", "状态", "来源", "裁决理由"]


@dataclass
class Issue:
    level: str
    where: str
    code: str = ""
    field: str = ""
    column: str = ""
    message: str = ""
    sample: str = ""

    def as_row(self) -> dict:
        return {"级别": self.level, "位置": self.where, "编号": self.code, "字段": self.field, "列": self.column,
                "说明": self.message, "片段（已打码）": self.sample}


@dataclass
class Record:
    row: Row
    code: str
    field: str
    grade: str | None
    reason: str | None
    channel: str
    value: str          # 显示用（保留原文标点）
    updated: str
    collected: str
    collector: str
    evidence: str
    note: str
    form: str
    status: str = SETTLED
    decision_note: str = ""
    value_key: str = ""   # 比对用（全半角统一）

    @property
    def signature(self) -> tuple:
        return (self.grade, self.reason, self.value_key, self.channel, self.updated)

    def as_row(self, form: str = "") -> dict:
        f = F.FIELD_BY_CODE.get(self.field)
        skip = ("身份证号", "银行卡号") if self.field == "P1" else ()
        out = {"编号": self.code, "形态": form, "层": f.layer if f else "", "字段": self.field, "字段名": f.name if f else "",
               "渠道": self.channel, "档位": self.grade or "", "缺失原因": self.reason or "", "值": self.value,
               "最近更新日": self.updated, "采集日": self.collected, "采集人": self.collector, "证据文件": self.evidence,
               "备注": self.note, "状态": self.status, "来源": self.row.where, "裁决理由": self.decision_note}
        out.update(self.row.extra)
        return {k: privacy.redact(str(v), skip if k == "值" else ()) for k, v in out.items()}


# ---------------------------------------------------------------- 逐行读取与校验

def _scan_privacy(rec_where: str, code: str, field: str, column: str, value: str, issues: list) -> None:
    skip = ("身份证号", "银行卡号") if field == "P1" and column == "值" else ()
    for kind, sample in privacy.personal_hits(value, skip):
        rule = "网址只存加密原件，表里不写（红线 5）" if kind == "网址" else "个人信息不进表；电话只记“是否相同”（红线 2）"
        issues.append(Issue(ERROR, rec_where, code, field, column, f"疑似{kind}：{rule}", sample))


def parse_row(row: Row, issues: list, has_columns: set) -> Record | None:
    d, where = row.data, row.where
    raw_code, raw_field = d.get("编号", ""), d.get("字段", "")
    code, field = F.merchant_code(raw_code), F.field_code(raw_field)
    if not F.text(raw_code):
        issues.append(Issue(ERROR, where, "", field, "编号", "编号空着"))
    elif not re.fullmatch(F.CODE_PATTERN, code):
        issues.append(Issue(ERROR, where, code, field, "编号", f"编号“{F.text(raw_code)}”应写成 M001 这样"))
    if not field:
        issues.append(Issue(ERROR, where, code, "", "字段", f"认不出的字段“{F.text(raw_field)}”（应为 P1–P17、J1–J7、S1–S6）"))
    grade, reason, value = F.grade(d.get("档位")), F.reason(d.get("缺失原因")), F.text(d.get("值"))
    channel = F.channel(d.get("渠道"))
    rec = Record(row, code, field, grade, reason, channel, F.clean(d.get("值")),
                 F.date(d.get("最近更新日")) or "", F.date(d.get("采集日")) or "",
                 F.clean(d.get("采集人")) or Path(row.file).stem, F.clean(d.get("证据文件")), F.clean(d.get("备注")),
                 F.form(d.get("形态")), value_key=value)
    meta = F.FIELD_BY_CODE.get(field)
    add = lambda level, column, message, sample="": issues.append(Issue(level, where, code, field, column, message, sample))  # noqa: E731

    if meta and F.text(d.get("字段名")):
        written = F.text(d.get("字段名")).replace(" ", "")
        expect = meta.name.replace(" ", "")
        if written not in expect and expect not in written:
            add(NOTE, "字段名", f"{field} 是“{meta.name}”，这一行写的是“{F.text(d.get('字段名'))}”，请核对是不是错行")
    if grade is None:
        add(ERROR, "档位", "档位空着——查不到也要按五档填，不许留空" if not F.text(d.get("档位"))
            else f"档位“{F.text(d.get('档位'))}”不在五档里（1／0.5／0／−1／−2）")
    if reason is None:
        add(ERROR, "缺失原因", f"认不出的缺失原因“{F.text(d.get('缺失原因'))}”（填 ①–⑦）")
    elif grade == "1" and reason:
        add(ERROR, "缺失原因", f"档位 1 不用填缺失原因（这一行填了 {reason}），两者矛盾，请核对")
    elif grade and grade != "1":
        allowed = [m for m, (g, _) in F.REASONS.items() if g == grade]
        if not reason:
            add(ERROR, "缺失原因", f"档位 {grade} 必须选一个缺失原因：" + "、".join(f"{m}{F.REASONS[m][1]}" for m in allowed))
        elif reason not in allowed:
            add(ERROR, "缺失原因", f"缺失原因 {reason}（{F.REASONS[reason][1]}）对应档位 {F.REASONS[reason][0]}，这一行填的是 {grade}")

    if grade == "0" and value in F.NOTHING_FOUND:
        add(NOTE, "档位", f"值写的是“{value}”：查了确实没有应填档位 1、值 0（清白不是缺失）")
    elif grade in ("0", "-1", "-2") and value and value not in ("—", "-", "/"):
        add(NOTE, "值", f"档位 {grade} 表示没取到，值应空着", privacy.mask(value))
    if grade == "1" and not value:
        add(NOTE, "值", "档位 1 但值空着（查了确实没有请写 0 或“无”）")
    if meta and grade in ("1", "0.5") and value:
        if field in F.JUDGEMENT_ONLY:
            norm = JUDGEMENT_SYNONYMS.get(value, value)
            if norm not in F.JUDGEMENT_ONLY[field]:
                level = ERROR if field in ("P7", "J3") else NOTE
                add(level, "值", f"{field} 只记“{'／'.join(F.JUDGEMENT_ONLY[field])}”" + ("，不写姓名、证件号（红线 2）" if level == ERROR else ""),
                    "" if level == ERROR else privacy.mask(value))  # 人名连打码片段也不给，按位置回原表找
                if level == ERROR:  # 这一格可能就是人名，输出里一律隐去
                    rec.value = rec.value_key = HIDDEN
            else:
                rec.value = rec.value_key = norm
        if field in F.COUNT_ONLY:
            if value in F.NOTHING_FOUND:
                rec.value = rec.value_key = "0"
            elif not re.fullmatch(r"\d+\s*条?", value):
                add(ERROR, "值", f"{field} 只记条数，不抄投诉内容和投诉人（红线 2）")
                rec.value = rec.value_key = HIDDEN
        if field == "P1" and grade == "1":
            rec.value = rec.value_key = value.upper()
            problem = F.credit_code_problem(rec.value)
            if problem:
                add(NOTE, "值", problem, privacy.mask(rec.value))

    for column, raw in (("最近更新日", d.get("最近更新日")), ("采集日", d.get("采集日"))):
        if F.date(raw) is None:
            add(NOTE, column, f"日期“{F.text(raw)}”认不出，请写成 2026-11-13 这样")
    if "最近更新日" in has_columns and field in F.UPDATE_LAG_FIELDS and grade in ("1", "0.5") and not rec.updated:
        add(NOTE, "最近更新日", f"{field} 要算更新滞后，请填“最近更新日”")
    if "渠道" in has_columns:
        if meta and channel and channel not in meta.channels:
            add(NOTE, "渠道", f"{field} 按字段表从“{'／'.join(meta.channels)}”取，这一行写的是“{channel}”")
        if not channel and grade in ("1", "0.5"):
            add(NOTE, "渠道", "取到了数据但渠道空着")
    if "采集人" in has_columns and not F.text(d.get("采集人")):
        add(NOTE, "采集人", "采集人空着")
    for name in [n for n in re.split(r"[;；、,，\s]+", rec.evidence) if n]:
        match = F.EVIDENCE_NAME.match(name)
        if not match:
            add(NOTE, "证据文件", "文件名不合命名规则：编号_字段_渠道_YYYYMMDD-HHMM_采集人", privacy.redact(name))
        elif (match.group("code"), F.field_code(match.group("field"))) != (code, field):
            add(NOTE, "证据文件", "文件名里的编号或字段和这一行对不上", privacy.redact(name))

    for column, content in (("值", value), ("备注", rec.note), ("渠道", channel), ("证据文件", rec.evidence),
                            ("字段名", F.text(d.get("字段名")))) + tuple(row.extra.items()):
        _scan_privacy(where, code, field, column, content, issues)

    if not re.fullmatch(F.CODE_PATTERN, code) or not field:
        return None
    return rec


def load(paths: list, columns: dict, sheet: str | None, issues: list) -> tuple[list, list]:
    records, tables = [], []
    for path in paths:
        try:
            table = read_table(Path(path), columns, sheet)
        except TableError as error:
            issues.append(Issue(ERROR, Path(path).name, message=str(error)))
            continue
        tables.append(table)
        has = set(table.mapping)
        if "最近更新日" not in has:
            issues.append(Issue(NOTE, table.path.name, column="最近更新日",
                                message="表里没有“最近更新日”列：P11、P13、P15、S3、S4 算更新滞后要用"))
        if table.unknown:
            issues.append(Issue(NOTE, table.path.name, message="认不出的列（原样带进合并表）：" + "、".join(table.unknown)))
        for row in table.rows:
            rec = parse_row(row, issues, has)
            if rec:
                records.append(rec)
    return records, tables


# ---------------------------------------------------------------- 去重、冲突、裁决

def _agree(a: Record, b: Record) -> bool:
    """档位、缺失原因、值相同；渠道和更新日一样或有一边空着，算同一个说法。"""
    return (a.grade, a.reason, a.value_key) == (b.grade, b.reason, b.value_key) and \
        all(x == y or not x or not y for x, y in ((a.channel, b.channel), (a.updated, b.updated)))


def _fuller(a: Record, b: Record) -> Record:
    return b if (bool(b.channel) + bool(b.updated)) > (bool(a.channel) + bool(a.updated)) else a


def _clusters(recs: list) -> list[tuple[Record, list]]:
    """把同一项的多条记录按“说法”分组。返回 [(代表记录, [记录…])]，代表记录取信息最全的那条。"""
    groups = []
    for rec in recs:
        for i, (rep, members) in enumerate(groups):
            if _agree(rep, rec):
                members.append(rec)
                groups[i] = (_fuller(rep, rec), members)
                break
        else:
            groups.append((rec, [rec]))
    return groups


def dedup(records: list) -> tuple[dict, dict, list]:
    """返回（已定 {key: Record}，冲突 {key: [[同一说法的记录…], …]}，去重日志）。
    完全重复 → 留信息最全的一条；只有 −2 和一种真说法 → 补采覆盖 −2；其余两种以上说法 → 冲突，交人裁决。"""
    groups = defaultdict(list)
    for rec in records:
        groups[(rec.code, rec.field)].append(rec)
    settled, conflicts, log = {}, {}, []
    for key, recs in groups.items():
        clusters = _clusters(recs)
        real = [(rep, members) for rep, members in clusters if rep.grade != "-2"]
        if len(clusters) > 1 and len(real) != 1:
            conflicts[key] = [members for _, members in clusters]
            continue
        keep = (real or clusters)[0][0]
        settled[key] = keep
        log += [_log(key, "补采覆盖 −2" if r.grade == "-2" and keep.grade != "-2" else "完全重复", keep, r)
                for r in recs if r is not keep]
    return settled, conflicts, log


def _log(key, action, keep: Record, drop: Record) -> dict:
    return {"编号": key[0], "字段": key[1], "处理": action, "保留": keep.row.where, "去掉": drop.row.where,
            "去掉的档位": drop.grade or "", "去掉的值": privacy.redact(drop.value)}


def conflict_rows(conflicts: dict) -> list:
    rows = []
    for (code, field), versions in sorted(conflicts.items(), key=lambda kv: (kv[0][0], F.FIELD_ORDER.get(kv[0][1], 99))):
        for number, recs in enumerate(versions, start=1):
            for r in recs:
                row = r.as_row()
                rows.append({"编号": code, "字段": field, "字段名": row["字段名"], "版本": number, "档位": row["档位"],
                             "缺失原因": row["缺失原因"], "值": row["值"], "渠道": row["渠道"], "最近更新日": row["最近更新日"],
                             "采集人": row["采集人"], "来源": row["来源"], "裁决": "", "理由": ""})
    return rows


CONFLICT_HEADER = ["编号", "字段", "字段名", "版本", "档位", "缺失原因", "值", "渠道", "最近更新日", "采集人", "来源", "裁决", "理由"]


def apply_decisions(path: Path, columns: dict, conflicts: dict, settled: dict, issues: list) -> None:
    cols = dict(columns, 裁决=["裁决"], 理由=["理由", "裁决理由"])
    try:
        table = read_table(path, cols, required=("编号", "字段", "裁决"))
    except TableError as error:
        issues.append(Issue(ERROR, Path(path).name, message=str(error)))
        return
    chosen = defaultdict(list)
    for row in table.rows:
        if F.text(row.data.get("裁决")) in ADOPT:
            chosen[(F.merchant_code(row.data.get("编号")), F.field_code(row.data.get("字段")))].append(row)
    for key, rows in chosen.items():
        where = rows[0].where
        if key not in conflicts:
            issues.append(Issue(NOTE, where, *key, "裁决", "这条裁决用不上了：现在这一项没有冲突（可能原表已改）"))
            continue
        if len(rows) > 1:
            issues.append(Issue(ERROR, where, *key, "裁决", f"同一项标了 {len(rows)} 个“采用”，只能选一个"))
            continue
        reason_text = F.clean(rows[0].data.get("理由"))
        if not reason_text:
            issues.append(Issue(ERROR, where, *key, "理由", "裁决要写理由（定以哪个为准、为什么）"))
            continue
        rec = parse_row(rows[0], issues, set(table.mapping))
        if rec is None:
            continue
        rec.status, rec.decision_note = DECIDED, reason_text
        if not F.text(rows[0].data.get("采集人")):
            rec.collector = conflicts[key][0][0].collector
        settled[key] = rec
        del conflicts[key]


# ---------------------------------------------------------------- 名单

def load_roster(path: Path, issues: list) -> dict:
    try:
        table = read_table(path, {k: list(v) for k, v in ROSTER_COLUMNS.items()}, required=("编号",))
    except TableError as error:
        issues.append(Issue(ERROR, Path(path).name, message=str(error)))
        return {}
    roster, by_credit = {}, defaultdict(list)
    for row in table.rows:
        d = row.data
        code = F.merchant_code(d.get("编号"))
        entry = {"名称": F.text(d.get("名称")), "名称原文": F.clean(d.get("名称")), "信用代码": F.text(d.get("信用代码")).upper(), "行业": F.text(d.get("行业")),
                 "区": F.text(d.get("区")), "形态": F.form(d.get("形态")), "where": row.where}
        if code in roster:
            issues.append(Issue(ERROR, row.where, code, message="名单里编号重复"))
        roster[code] = entry
        if "信用代码" in table.mapping:
            if not entry["信用代码"]:
                issues.append(Issue(ERROR, row.where, code, column="信用代码", message="名单要求每家都有信用代码（S0 卡点）"))
            else:
                problem = F.credit_code_problem(entry["信用代码"])
                if problem:
                    issues.append(Issue(NOTE, row.where, code, column="信用代码", message=problem, sample=privacy.mask(entry["信用代码"])))
                by_credit[entry["信用代码"]].append(code)
        if "形态" in table.mapping and entry["形态"] not in F.FORMS:
            issues.append(Issue(ERROR, row.where, code, column="形态",
                                message=f"形态“{entry['形态'] or '空'}”不在样本范围（只收个体户、有限公司）"))
    for credit, codes in by_credit.items():
        if len(codes) > 1:
            issues.append(Issue(ERROR, Path(path).name, "、".join(codes), column="信用代码",
                                message="同一信用代码出现在多个编号：名单里有重复主体（S0 卡点）", sample=privacy.mask(credit)))
    return roster


def roster_quota_notes(roster: dict) -> list[str]:
    """第一节“样本口径”：给贾子倩、张萌参考，不是脚本能定的事。"""
    notes = []
    if len(roster) != 30:
        notes.append(f"名单 {len(roster)} 家（计划 30 家，含试点 M001）")
    districts = Counter(e["区"] for e in roster.values() if e["区"])
    if districts and len(districts) < 4:
        notes.append(f"只覆盖 {len(districts)} 个区（计划 ≥4 区）")
    notes += [f"{d} {n} 家（单区计划 ≤12 家）" for d, n in districts.items() if n > 12]
    industries = Counter(_industry(e["行业"]) for e in roster.values() if e["行业"])
    if industries:
        for name, quota in INDUSTRY_QUOTA.items():
            if industries.get(name, 0) != quota:
                notes.append(f"{name} {industries.get(name, 0)} 家（计划 {quota} 家）")
    forms = Counter(e["形态"] for e in roster.values() if e["形态"])
    for name in F.FORMS:
        if forms and forms.get(name, 0) < 10:
            notes.append(f"{name} {forms.get(name, 0)} 家（计划 ≥10 家）")
    return notes


def _industry(value: str) -> str:
    for name, keys in (("健身", ("健身",)), ("教培", ("教培", "培训", "教育")), ("美容美发", ("美容", "美发")), ("餐饮储值", ("餐饮",))):
        if any(k in value for k in keys):
            return name
    return value


# ---------------------------------------------------------------- 商户层面的检查

def merchant_forms(settled: dict, roster: dict, records: list, issues: list) -> dict:
    by_column = defaultdict(Counter)
    for r in records:
        if r.form:
            by_column[r.code][r.form] += 1
    forms = {}
    for code in sorted({k[0] for k in settled} | set(roster) | set(by_column)):
        p3 = settled.get((code, "P3"))
        from_p3 = F.form(p3.value) if p3 and p3.grade in ("1", "0.5") else ""
        from_roster = roster.get(code, {}).get("形态", "")
        from_column = by_column[code].most_common(1)[0][0] if by_column[code] else ""
        value = from_p3 or from_roster or from_column
        if from_p3 and from_roster and from_p3 != from_roster:
            issues.append(Issue(NOTE, "合表", code, "P3", "形态", f"P3 记的是{from_p3}，名单写的是{from_roster}"))
        if not value:
            issues.append(Issue(ERROR, "合表", code, "P3", "形态", "形态认不出（P3 没填或待裁决）：分母要按形态分开算"))
        elif value not in F.FORMS:
            issues.append(Issue(ERROR, "合表", code, "P3", "形态", f"形态“{value}”不在样本范围（只收个体户、有限公司）"))
        forms[code] = value
    return forms


def merchant_checks(settled: dict, conflicts: dict, forms: dict, roster: dict, issues: list) -> list:
    """缺行、−1 用法、重复主体、名单对照。返回缺行占位。"""
    placeholders = []
    codes = sorted(set(forms))
    present = {k[0] for k in list(settled) + list(conflicts)}
    for code in codes:
        for f in F.FIELDS:
            key = (code, f.code)
            if key not in settled and key not in conflicts:
                placeholders.append({"编号": code, "形态": forms.get(code, ""), "层": f.layer, "字段": f.code, "字段名": f.name,
                                     "状态": MISSING})
                if code in present:  # 整家没采的，下面按名单报一条，不刷 30 条
                    issues.append(Issue(ERROR, "合表", code, f.code, "", f"缺行：没有 {f.code} {f.name} 这一行（查不到也要按五档填）"))
    for (code, field), rec in settled.items():
        form = forms.get(code, "")
        if form in F.EXPECTED_MINUS1:
            expected = F.EXPECTED_MINUS1[form]
            if rec.grade == "-1" and field not in expected:
                issues.append(Issue(NOTE, rec.row.where, code, field, "档位",
                                    f"−1 只给“形态上根本没有这一项”（例：个体户的参保人数）；{form}的 {field} 请再确认是 0 还是 −1"))
            if field in expected and rec.grade not in ("-1", None):
                issues.append(Issue(NOTE, rec.row.where, code, field, "档位", f"{form}结构上没有这一项，{field} 应填 −1"))
    for field, label, level in (("P1", "信用代码", ERROR), ("P2", "企业名称", NOTE)):
        seen = defaultdict(list)
        for (code, f), rec in settled.items():
            if f == field and rec.grade == "1" and rec.value_key:
                seen[rec.value_key].append(code)
        for value, where in seen.items():
            if len(where) > 1:
                message = "疑似同一主体用了两个编号" if field == "P1" else "同名不一定同主体，请核对信用代码"
                issues.append(Issue(level, "合表", "、".join(sorted(where)), field, "值", f"{label}相同：{message}", privacy.mask(value)))
    if roster:
        for code in codes:
            if code not in roster:
                issues.append(Issue(ERROR, "合表", code, message="名单里没有这个编号（多采了，或编号写错）"))
        for code, entry in roster.items():
            if code not in present:
                issues.append(Issue(ERROR, entry["where"], code, message="名单里有、采集表里没有（30 行全缺）：缺 1 家不许用别的店顶替"))
            p1 = settled.get((code, "P1"))
            if entry["信用代码"] and p1 and p1.grade == "1" and p1.value and p1.value != entry["信用代码"]:
                issues.append(Issue(ERROR, p1.row.where, code, "P1", "值", "P1 和名单的信用代码对不上：是不是采错了店", privacy.mask(p1.value)))
    return placeholders


# ---------------------------------------------------------------- 计数（第四节分母规则）

def grade_counts(rows: list, forms: dict) -> dict:
    """按形态分开计数，再合计。应采行 = 应有行 − (−1)；有效行 = 应采行 − (−2)。"""
    out = {}
    groups = {name: [c for c, f in forms.items() if f == name] for name in F.FORMS}
    groups["其他/未知"] = [c for c, f in forms.items() if f not in F.FORMS]
    groups["合计"] = list(forms)
    for name, codes in groups.items():
        if not codes and name == "其他/未知":
            continue
        mine = [r for r in rows if r["编号"] in codes]
        counter = Counter(r["档位"] for r in mine if r.get("状态") in (SETTLED, DECIDED) and r.get("档位"))
        expected = len(codes) * len(F.FIELDS)
        should = expected - counter["-1"]
        valid = should - counter["-2"]
        out[name] = {"家数": len(codes), "应有行": expected, **{g: counter[g] for g in F.GRADES},
                     "未定": expected - sum(counter.values()), "应采行": should, "有效行": valid,
                     "有效行占比": f"{valid / should:.1%}" if should else "—"}
    return out


# ---------------------------------------------------------------- 试点对照、脱敏

def side_by_side(records: list) -> tuple[list, list]:
    collectors = list(dict.fromkeys(r.collector for r in records))
    groups = defaultdict(dict)
    for r in records:
        groups[(r.code, r.field)].setdefault(r.collector, r)
    header = ["编号", "字段", "字段名"] + collectors + ["是否一致"]
    rows = []
    for (code, field), by in sorted(groups.items(), key=lambda kv: (kv[0][0], F.FIELD_ORDER.get(kv[0][1], 99))):
        cells = {c: "｜".join(x or "—" for x in (by[c].grade, by[c].reason, privacy.redact(by[c].value)))
                 if c in by else "（没填）" for c in collectors}
        same = len({by[c].signature for c in by}) == 1 and len(by) == len(collectors)
        rows.append({"编号": code, "字段": field, "字段名": F.FIELD_BY_CODE[field].name, **cells, "是否一致": "一致" if same else "有分歧"})
    return header, rows


def desensitize(rows: list, settled: dict, roster: dict) -> tuple[list, list, list]:
    """店名换编号；信用代码、企业名称、注册地址整格换掉；案号、决定书号换占位。返回（脱敏行，处理记录，残留）。"""
    names = {}
    for code, e in roster.items():
        names.update({n: code for n in (e.get("名称"), e.get("名称原文")) if n})
    for (code, field), rec in settled.items():
        if field == "P2":
            names.update({n: code for n in (rec.value, rec.value_key) if n})
    done, left = [], []
    out = []
    for row in rows:
        new = dict(row)
        for column, value in row.items():
            if column in ("编号", "字段", "字段名", "层", "形态", "档位", "缺失原因", "状态") or not value:
                continue
            whole_cell = row.get("字段") in ("P1", "P2") or (row.get("字段") == "P10" and value not in ("一致", "不一致"))
            if column == "值" and whole_cell:
                new[column] = "（已脱敏）"
                done.append({"编号": row["编号"], "字段": row.get("字段", ""), "列": column, "处理": "整格换掉"})
                continue
            cleaned, what = privacy.scrub(str(value), names)
            if what:
                new[column] = cleaned
                done.append({"编号": row["编号"], "字段": row.get("字段", ""), "列": column, "处理": "、".join(dict.fromkeys(what))})
        for column, value in new.items():
            for kind, sample in privacy.identifying_hits(str(value), tuple(names)) + privacy.personal_hits(str(value)):
                left.append({"编号": new["编号"], "字段": new.get("字段", ""), "列": column, "残留": kind, "片段（已打码）": sample})
        out.append(new)
    return out, done, left


# ---------------------------------------------------------------- 报告

def _table(header: list, rows: list) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(r.get(h, "")) for h in header) + " |" for r in rows]
    return lines


def report(ctx: dict) -> str:
    counts, issues = ctx["counts"], ctx["issues"]
    errors = [i for i in issues if i.level == ERROR]
    notes = [i for i in issues if i.level == NOTE]
    total = counts.get("合计", {})
    pending = ctx["pending"]
    lines = [f"# 合表报告（{ctx['when']}）", "",
             f"输入 {len(ctx['inputs'])} 个文件、{ctx['raw_rows']} 行：" + "、".join(ctx["inputs"]), "",
             "## 结论", ""]
    blockers = []
    if errors:
        blockers.append(f"{len(errors)} 条错误")
    if pending[PENDING]:
        blockers.append(f"{pending[PENDING]} 项待裁决")
    if pending[MISSING]:
        blockers.append(f"{pending[MISSING]} 行缺行")
    if total.get("-2"):
        blockers.append(f"{total['-2']} 行 −2 没补完")
    lines += [f"- 商户 {total.get('家数', 0)} 家，应有 {total.get('应有行', 0)} 行（每家 30 个字段）；"
              f"已定 {pending[SETTLED]}、已裁决 {pending[DECIDED]}、待裁决 {pending[PENDING]} 项、缺行 {pending[MISSING]}。",
              f"- 去重：完全重复 {ctx['dup']} 行，补采覆盖 −2 {ctx['superseded']} 行（明细见 去重记录.csv）。",
              f"- 质检：错误 {len(errors)} 条、提醒 {len(notes)} 条（明细见 质检提示.csv）。",
              "- 能不能封存：" + ("可以（没有错误、待裁决、缺行和 −2）。" if not blockers else "还不行——" + "、".join(blockers) + "。"), ""]
    lines += ["## 五档计数（按形态分开，再合计）", "",
              "应采行 = 应有行 − (−1 计数)；有效行 = 应采行 − (−2 计数)。0.5 在算可得率时按半行计——可得率矩阵由贾子倩出，这里只核对行数和分母。", ""]
    header = ["形态", "家数", "应有行", "1", "0.5", "0", "-1", "-2", "未定", "应采行", "有效行", "有效行占比"]
    lines += _table(header, [{"形态": k, **v} for k, v in counts.items()])
    if pending[PENDING] or pending[MISSING]:
        lines += ["", "> 还有待裁决或缺行，以上是暂算。"]
    faults = ctx["faults"]
    lines += ["", f"## 还没补完的 −2（{len(faults)} 行，11.17 24:00 前补完；补不上的在复核记录注明）", ""]
    lines += [f"- {r['编号']} {r['字段']} {r['字段名']}（{r['渠道'] or '渠道未填'}，{r['采集人']}）" for r in faults[:40]] or ["- 没有"]
    lines += ["", f"## 冲突（{len(ctx['conflicts'])} 项，交贾子倩裁决）", "",
              "在 冲突清单.csv 里每一项选一行，在“裁决”列写“采用”、在“理由”列写理由，再加 --decisions 重跑。", ""]
    lines += [f"- {code} {field} {F.FIELD_BY_CODE[field].name}：{len(v)} 种说法" for (code, field), v in sorted(ctx["conflicts"].items())[:40]] or ["- 没有"]
    lines += ["", f"## 错误（{len(errors)} 条，前 30 条）", ""]
    lines += [f"- {i.where} {i.code} {i.field} {i.column}：{i.message}" + (f"（{i.sample}）" if i.sample else "") for i in errors[:30]] or ["- 没有"]
    if ctx["roster_notes"] is not None:
        lines += ["", "## 名单口径核对（给贾子倩、张萌参考）", ""]
        lines += [f"- {n}" for n in ctx["roster_notes"]] or ["- 与第一节样本口径一致"]
    if ctx.get("pilot"):
        lines += ["", f"## 试点逐字段对照（{ctx['pilot']['split']} 个字段有分歧 / 共 {ctx['pilot']['total']} 个）", "",
                  "逐字段对照表.csv 把每个人的“档位｜缺失原因｜值”并排；对表会逐行定口径。", ""]
    if ctx.get("desensitized"):
        left = ctx["desensitized"]["left"]
        lines += ["", "## 脱敏版", "",
                  f"- 合并表_脱敏版.csv：处理 {ctx['desensitized']['done']} 格；残留 {len(left)} 格" + ("（见 脱敏记录.csv，必须清零才能外发）" if left else "。")]
    lines += ["", "## 封存指纹", "", f"- 合并表.csv SHA-256：`{ctx['digest']}`",
              "- 封存后改数据须队长签字；写申报书只引封存表里的数，不重算。", "",
              "## 提醒", "",
              "- 真实数据只放学院提供的存储或本地加密包；不进 git、不进个人网盘和自动同步盘、不进微信群/QQ 群（红线 6）。",
              "- 所有输出已对疑似个人信息打码；原表里如果有，请回原表删掉。"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- 主流程

def run(paths: list, out: Path | None = None, roster_path: Path | None = None, decisions: Path | None = None,
        columns_path: Path | None = None, sheet: str | None = None, pilot: bool = False,
        desensitize_out: bool = False) -> dict:
    issues = []
    columns = load_column_map(columns_path)
    out_dir = safe_out_dir(out)
    issues += [Issue(NOTE, "输入", message=w) for w in repo_input_warnings(paths + ([roster_path] if roster_path else []))]
    roster = load_roster(Path(roster_path), issues) if roster_path else {}
    records, tables = load(paths, columns, sheet, issues)
    settled, conflicts, log = dedup(records)
    if decisions:
        apply_decisions(Path(decisions), columns, conflicts, settled, issues)
    forms, placeholders = {}, []
    if records:  # 只核名单时不算缺行
        forms = merchant_forms(settled, roster, records, issues)
        placeholders = merchant_checks(settled, conflicts, forms, roster, issues)

    merged = [rec.as_row(forms.get(code, "")) for (code, _), rec in settled.items()]
    for (code, field), versions in conflicts.items():
        f = F.FIELD_BY_CODE[field]
        merged.append({"编号": code, "形态": forms.get(code, ""), "层": f.layer, "字段": field, "字段名": f.name, "状态": PENDING,
                       "来源": "、".join(r.row.where for v in versions for r in v), "备注": "见冲突清单"})
    merged += placeholders
    merged.sort(key=lambda r: (r["编号"], F.FIELD_ORDER.get(r["字段"], 99)))
    extras = list(dict.fromkeys(k for t in tables for k in t.unknown))
    header = MERGED_HEADER + [k for k in extras if k not in MERGED_HEADER]

    write_csv(out_dir / "合并表.csv", header, merged)
    write_csv(out_dir / "冲突清单.csv", CONFLICT_HEADER, conflict_rows(conflicts))
    write_csv(out_dir / "去重记录.csv", ["编号", "字段", "处理", "保留", "去掉", "去掉的档位", "去掉的值"], log)
    counts = grade_counts(merged, forms)
    status = Counter(r.get("状态") for r in merged)
    ctx = {"when": datetime.now().strftime("%Y-%m-%d %H:%M"), "inputs": [t.path.name for t in tables],
           "raw_rows": sum(len(t.rows) for t in tables), "counts": counts, "issues": issues,
           "pending": {SETTLED: status[SETTLED], DECIDED: status[DECIDED], PENDING: status[PENDING], MISSING: status[MISSING]},
           "dup": sum(1 for x in log if x["处理"] == "完全重复"), "superseded": sum(1 for x in log if x["处理"] != "完全重复"),
           "faults": [r for r in merged if r.get("档位") == "-2"], "conflicts": conflicts,
           "roster_notes": roster_quota_notes(roster) if roster else None, "digest": sha256(out_dir / "合并表.csv")}
    if pilot:
        pilot_header, pilot_rows = side_by_side(records)
        write_csv(out_dir / "逐字段对照表.csv", pilot_header, pilot_rows)
        ctx["pilot"] = {"split": sum(1 for r in pilot_rows if r["是否一致"] != "一致"), "total": len(pilot_rows)}
    if desensitize_out:
        clean, done, left = desensitize(merged, settled, roster)
        write_csv(out_dir / "合并表_脱敏版.csv", header, clean)
        write_csv(out_dir / "脱敏记录.csv", ["编号", "字段", "列", "处理", "残留", "片段（已打码）"], done + left)
        ctx["desensitized"] = {"done": len(done), "left": left}
        issues += [Issue(ERROR, "脱敏版", x["编号"], x["字段"], x["列"], f"脱敏版里还有{x['残留']}", x["片段（已打码）"]) for x in left]
    write_csv(out_dir / "质检提示.csv", ["级别", "位置", "编号", "字段", "列", "说明", "片段（已打码）"], [i.as_row() for i in issues])
    (out_dir / "合表报告.md").write_text(report(ctx), encoding="utf-8")
    ctx["out"] = out_dir
    ctx["merged"] = merged
    return ctx


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="A 线采集表合表、去重、质检（真实数据不进仓库）")
    parser.add_argument("files", nargs="*", type=Path, help="各人的采集表（.csv / .xlsx）")
    parser.add_argument("--out", type=Path, help="输出目录（默认 research/out/，不进 git）")
    parser.add_argument("--roster", type=Path, help="抽样名单（编号、名称、信用代码、行业、区、形态）")
    parser.add_argument("--decisions", type=Path, help="贾子倩裁决过的冲突清单")
    parser.add_argument("--columns", type=Path, help="列名映射 JSON（表头终版列名不同时用）")
    parser.add_argument("--sheet", help="Excel 工作表名（默认第一个）")
    parser.add_argument("--pilot", action="store_true", help="试点：另出逐字段对照表")
    parser.add_argument("--desensitize", action="store_true", help="封存：另出脱敏版")
    parser.add_argument("--strict", action="store_true", help="封存前用：有待裁决、缺行或 −2 也算失败")
    args = parser.parse_args(argv)
    if not args.files and not args.roster:
        parser.error("至少给一个采集表，或用 --roster 只核名单")
    try:
        ctx = run(args.files, args.out, args.roster, args.decisions, args.columns, args.sheet, args.pilot, args.desensitize)
    except TableError as error:
        print(f"没法开始：{error}")
        return 2
    errors = [i for i in ctx["issues"] if i.level == ERROR]
    total = ctx["counts"].get("合计", {})
    print(f"商户 {total.get('家数', 0)} 家；已定 {ctx['pending'][SETTLED]}、已裁决 {ctx['pending'][DECIDED]}、"
          f"待裁决 {ctx['pending'][PENDING]}、缺行 {ctx['pending'][MISSING]}；错误 {len(errors)} 条")
    if total:
        print(f"应采行 {total['应采行']}，有效行 {total['有效行']}（{total['有效行占比']}）；−2 还有 {total['-2']} 行")
    print(f"输出在：{ctx['out']}（先看 合表报告.md）")
    unfinished = ctx["pending"][PENDING] or ctx["pending"][MISSING] or total.get("-2")
    return 1 if errors or (args.strict and unfinished) else 0


if __name__ == "__main__":
    raise SystemExit(main())
