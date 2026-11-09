"""调研工具测试用的合成数据：店名都是“测试样例…”，信用代码以 00 开头（现实中不存在这种代码）。"""

from __future__ import annotations

import csv
from pathlib import Path

from research import fields as F

HEADER = ["编号", "字段", "字段名", "渠道", "档位", "缺失原因", "值", "最近更新日", "采集日", "采集人", "证据文件", "备注"]


def credit_code(n: int) -> str:
    first17 = f"00420100MA{n:07d}"
    return first17 + F.credit_check_char(first17)


def merchant_rows(code: str, form: str = "个体户", who: str = "测试员甲", n: int | None = None) -> list[dict]:
    n = int(code[1:]) if n is None else n
    values = {
        "P1": ("1", "", credit_code(n)), "P2": ("1", "", f"测试样例健身店{n:03d}"),
        "P3": ("1", "", "个体工商户" if form == "个体户" else "有限责任公司"), "P4": ("1", "", "存续"),
        "P5": ("1", "", "2023-05-12"), "P6": ("1", "", "10 万元"), "P7": ("1", "", "一致"), "P8": ("1", "", "含会员卡"),
        "P9": ("-1", "⑥", "") if form == "个体户" else ("1", "", "3"), "P10": ("1", "", "一致"),
        "P11": ("1", "", "1 次（地址）"), "P12": ("1", "", "0"), "P13": ("1", "", "未列入"), "P14": ("1", "", "否"),
        "P15": ("1", "", "按时"), "P16": ("1", "", "0"), "P17": ("1", "", "否"),
        "J1": ("1", "", "0"), "J2": ("1", "", "无"), "J3": ("1", "", "否"), "J4": ("1", "", "0"), "J5": ("0", "④", ""),
        "J6": ("1", "", "0"), "J7": ("1", "", "否"),
        "S1": ("0", "④", ""), "S2": ("1", "", "营业中"), "S3": ("1", "", "在售"), "S4": ("0.5", "③", "最近一条 2026-10-30"),
        "S5": ("1", "", "2"), "S6": ("0.5", "①", "区级汇总 35 条"),
    }
    rows = []
    for f in F.FIELDS:
        grade, reason, value = values[f.code]
        channel = f.channels[0]
        rows.append({"编号": code, "字段": f.code, "字段名": f.name, "渠道": channel, "档位": grade, "缺失原因": reason,
                     "值": value, "最近更新日": "2026-10-01" if f.code in F.UPDATE_LAG_FIELDS and grade != "0" else "",
                     "采集日": "2026-11-14", "采集人": who,
                     "证据文件": f"{code}_{f.code}_{channel}_20261114-1030_{who}.png" if grade == "1" else "", "备注": ""})
    return rows


def write(path: Path, rows: list[dict], header: list | None = None, encoding: str = "utf-8-sig") -> Path:
    header = header or HEADER
    with open(path, "w", encoding=encoding, newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def change(rows: list[dict], field: str, **values) -> list[dict]:
    out = [dict(r) for r in rows]
    for r in out:
        if r["字段"] == field:
            r.update(values)
    return out
