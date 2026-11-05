"""只读数据源：读取 7 张仿真数据表（CSV）。

查找顺序：
1. 环境变量 PREMAP_DATA_DIR 指定的目录；
2. 仓库里的 data/raw/（premap-starter 的正式仿真数据，贾子倩负责）——字段与界面契约一致时才使用；
3. standin/fixtures/（界面临时替身数据）。

这里只读不写；也不连接任何外部网站。
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
STANDIN_DIR = ROOT / "standin" / "fixtures"
RAW_DIR = ROOT / "data" / "raw"

# 界面契约要求的字段（正式数据字段不同时，在 docs/需要队友配合.md 里对齐）
REQUIRED_COLUMNS = {
    "stores": ("store_id", "store_name", "merchant_id", "district", "address", "category", "open_date"),
    "merchants": ("merchant_id", "merchant_name", "legal_rep_masked", "registered_capital_wan", "established_date", "status", "industry"),
    "business_changes": ("change_id", "merchant_id", "change_date", "change_type", "before_value", "after_value"),
    "complaints": ("complaint_id", "store_id", "complaint_date", "channel", "category", "amount_yuan", "status", "summary"),
    "judicial": ("case_id", "merchant_id", "filing_date", "case_type", "party_role", "amount_yuan", "status"),
    "relations": ("relation_id", "merchant_id", "related_id", "related_name", "relation_type", "related_status", "related_dishonest"),
    "store_ops": ("store_id", "month", "rating", "review_count", "prepaid_bonus_ratio", "promo_text", "closure_notice"),
}


def _read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def check_folder(folder: Path) -> list[str]:
    """返回不符合契约的问题清单；空列表表示可以用。"""
    problems = []
    for table, columns in REQUIRED_COLUMNS.items():
        path = folder / f"{table}.csv"
        if not path.exists():
            problems.append(f"缺少 {table}.csv")
            continue
        with open(path, newline="", encoding="utf-8-sig") as handle:
            header = next(csv.reader(handle), [])
        missing = [c for c in columns if c not in header]
        if missing:
            problems.append(f"{table}.csv 缺少字段：{'、'.join(missing)}")
    return problems


@dataclass
class DataSource:
    folder: Path
    label: str
    kind: str                                   # standin / raw / custom
    meta: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    # ---------------------------------------------------------------- 基本信息
    @cached_property
    def tables(self) -> dict[str, list[dict]]:
        return {name: _read_csv(self.folder / f"{name}.csv") for name in REQUIRED_COLUMNS}

    @property
    def as_of(self) -> date:
        return date.fromisoformat(self.meta.get("as_of") or date.today().isoformat())

    def table_counts(self) -> dict[str, int]:
        return {name: len(rows) for name, rows in self.tables.items()}

    def _unavailable(self, table: str, key: str) -> bool:
        return key in (self.meta.get("unavailable") or {}).get(table, [])

    # ---------------------------------------------------------------- 查询（全部只读）
    def stores(self) -> list[dict]:
        return list(self.tables["stores"])

    def store(self, store_id: str) -> Optional[dict]:
        return next((s for s in self.tables["stores"] if s["store_id"] == store_id), None)

    def merchant(self, merchant_id: str) -> Optional[dict]:
        return next((m for m in self.tables["merchants"] if m["merchant_id"] == merchant_id), None)

    def changes(self, merchant_id: str) -> list[dict]:
        return [r for r in self.tables["business_changes"] if r["merchant_id"] == merchant_id]

    def complaints(self, store_id: str) -> list[dict]:
        return [r for r in self.tables["complaints"] if r["store_id"] == store_id]

    def judicial(self, merchant_id: str) -> list[dict]:
        return [r for r in self.tables["judicial"] if r["merchant_id"] == merchant_id]

    def relations(self, merchant_id: str) -> Optional[list[dict]]:
        """None 表示数据不可得（数据源未覆盖），[] 表示查到了但没有关联。"""
        if self._unavailable("relations", merchant_id):
            return None
        return [r for r in self.tables["relations"] if r["merchant_id"] == merchant_id]

    def store_ops(self, store_id: str) -> Optional[list[dict]]:
        if self._unavailable("store_ops", store_id):
            return None
        rows = [r for r in self.tables["store_ops"] if r["store_id"] == store_id]
        return sorted(rows, key=lambda r: r["month"]) if rows else None


def _meta(folder: Path) -> dict:
    path = folder / "meta.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def load_data_source() -> DataSource:
    custom = os.environ.get("PREMAP_DATA_DIR", "").strip()
    if custom:
        folder = Path(custom)
        problems = check_folder(folder)
        if not problems:
            return DataSource(folder, f"自定义数据目录 {folder}", "custom", _meta(folder))
        fallback = load_standin()
        fallback.warnings.append(f"PREMAP_DATA_DIR 不可用：{'；'.join(problems)}")
        return fallback
    if RAW_DIR.exists():
        problems = check_folder(RAW_DIR)
        if not problems:
            return DataSource(RAW_DIR, "premap-starter 仿真数据（data/raw）", "raw", _meta(RAW_DIR))
        fallback = load_standin()
        fallback.warnings.append("data/raw 字段与界面契约不一致，暂用替身数据：" + "；".join(problems))
        return fallback
    return load_standin()


def load_standin() -> DataSource:
    return DataSource(STANDIN_DIR, "界面临时替身数据（standin/fixtures）", "standin", _meta(STANDIN_DIR))
