# -*- coding: utf-8 -*-
"""数据访问层：读取仿真数据（带缓存）。仅标准库。"""
import csv
import functools
import os

from src.config import DATA_DIR

NUM_FIELDS = {
    "merchants.csv": ["reg_capital", "employees_ss", "change_count_12m", "is_blowup"],
    "signals_monthly.csv": ["employees_ss", "complaints_cnt", "negative_ratio",
                            "legal_person_changed", "rent_dispute", "avg_rating", "review_cnt"],
    "complaints.csv": ["amount"],
    "judicial.csv": ["amount"],
    "stores.csv": ["monthly_rent", "area_sqm"],
    "prepaid_cards.csv": ["amount", "balance"],
}


@functools.lru_cache(maxsize=None)
def _load(fname: str):
    path = os.path.join(DATA_DIR, fname)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [dict(r) for r in csv.DictReader(f)]
    for r in rows:
        for k in NUM_FIELDS.get(fname, []):
            if k in r and r[k] not in (None, ""):
                try:
                    r[k] = float(r[k]) if "." in str(r[k]) else int(r[k])
                except ValueError:
                    pass
    return rows


def merchants():
    return _load("merchants.csv")


def stores():
    return _load("stores.csv")


def complaints():
    return _load("complaints.csv")


def judicial():
    return _load("judicial.csv")


def signals():
    return _load("signals_monthly.csv")


def relations():
    return _load("relations.csv")


def prepaid_cards():
    return _load("prepaid_cards.csv")


@functools.lru_cache(maxsize=1)
def merchant_index():
    return {m["merchant_id"]: m for m in merchants()}


@functools.lru_cache(maxsize=1)
def name_index():
    d = {}
    for m in merchants():
        d.setdefault(m["name"], []).append(m)
    return d


@functools.lru_cache(maxsize=1)
def brand_index():
    d = {}
    for m in merchants():
        d.setdefault(m["brand"], []).append(m)
    return d


def signals_of(mid: str):
    return [s for s in signals() if s["merchant_id"] == mid]


def complaints_of(mid: str):
    return [c for c in complaints() if c["merchant_id"] == mid]


def judicial_of(mid: str):
    return [j for j in judicial() if j["merchant_id"] == mid]


def stores_of(mid: str):
    return [s for s in stores() if s["merchant_id"] == mid]


def is_data_ready() -> bool:
    return len(merchants()) > 0
