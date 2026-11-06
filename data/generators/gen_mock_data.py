#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PreMap 仿真数据生成器（仅依赖 Python 标准库，可离线运行）

生成 7 张 CSV：merchants / stores / complaints / judicial /
signals_monthly / relations / prepaid_cards

用法：
    python data/generators/gen_mock_data.py --merchants 500 --seed 42 --out data/raw
"""
import argparse
import csv
import os
import random
from datetime import date

CATEGORIES = ["健身", "教培", "美容美发", "餐饮储值", "洗车", "摄影"]
DISTRICTS = ["南山区", "福田区", "宝安区", "龙岗区", "罗湖区", "龙华区"]
CITY = "深圳"
BRAND_POOL = ["悦动", "轻食", "美妍", "车管家", "优学", "映画", "莱美",
              "恒动", "简餐", "伊人", "力健", "童学", "靓车", "光影"]
SURNAME = ["陈", "李", "王", "张", "刘", "黄", "周", "吴", "郑", "冯"]
SERVICE_SUFFIX = {"健身": "健身", "教培": "教育", "美容美发": "美容",
                  "餐饮储值": "餐饮", "洗车": "汽车服务", "摄影": "摄影"}
COMPLAINT_CATS = ["退款难", "服务质量", "虚假宣传", "强制消费", "卷款跑路"]
CHANNELS = ["12315", "黑猫", "门店", "电话"]
COURT = ["深圳市南山区人民法院", "深圳市福田区人民法院", "深圳市宝安区人民法院"]

# 观测窗口：数据截止月（所有"当前"判断以此为准）
OBS_END = (2026, 6)
MONTHS_BACK = 12


def ym_add(ym, months):
    """(year, month) 加减月份。"""
    y, m = ym
    total = y * 12 + (m - 1) + months
    return total // 12, total % 12 + 1


def ym_str(ym):
    return f"{ym[0]:04d}-{ym[1]:02d}"


def month_range(end_ym, n):
    """返回 end_ym 之前 n 个月（含 end_ym）的列表，升序。"""
    return [ym_add(end_ym, -(n - 1 - i)) for i in range(n)]


def rand_date(rng, start: date, days: int) -> str:
    return (start + __import__("datetime").timedelta(days=rng.randint(0, days))).isoformat()


def gen(out_dir: str, n_merchants: int, seed: int):
    rng = random.Random(seed)
    os.makedirs(out_dir, exist_ok=True)

    months = month_range(OBS_END, MONTHS_BACK)

    # 三类画像占比：健康 70% / 预警 18% / 暴雷 12%
    n_blow = max(1, int(n_merchants * 0.12))
    n_warn = max(1, int(n_merchants * 0.18))
    n_ok = n_merchants - n_blow - n_warn
    archetypes = ["ok"] * n_ok + ["warn"] * n_warn + ["blow"] * n_blow
    rng.shuffle(archetypes)

    merchants, stores, complaints, judicial, signals, relations, cards = [], [], [], [], [], [], []

    brand_used = {}
    for i in range(n_merchants):
        mid = f"M{i + 1:04d}"
        arch = archetypes[i]
        cat = rng.choice(CATEGORIES)
        brand = rng.choice(BRAND_POOL)
        brand_used.setdefault(brand, []).append(mid)
        district = rng.choice(DISTRICTS)
        name = f"{brand}{SERVICE_SUFFIX[cat]}（{district[:2]}店）"
        legal = rng.choice(SURNAME) + "某"
        reg_year = rng.randint(2015, 2024)
        reg_date = f"{reg_year}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
        reg_capital = rng.choice([10, 30, 50, 80, 100, 200])

        base_ss = rng.randint(6, 40)
        status = "存续"
        blowup_date = ""
        is_blowup = 0
        if arch == "blow":
            is_blowup = 1
            _, bm = ym_add(OBS_END, rng.randint(1, 4))
            blowup_date = f"{ym_str(ym_add(OBS_END, rng.randint(1, 4)))}-{rng.randint(1, 28):02d}"
            status = rng.choice(["注销", "吊销"])

        change_count = rng.choice([0, 0, 1, 1, 2, 3])
        if arch != "ok":
            change_count = rng.choice([2, 3, 4])
        last_change = f"{ym_str(months[-1])}-{rng.randint(1, 28):02d}" if change_count else ""

        # 门店
        n_store = rng.randint(1, 3)
        store_ids = []
        for s in range(n_store):
            sid = f"ST-{i + 1:04d}-{s + 1}"
            store_ids.append(sid)
            lease_start = f"{rng.randint(2020, 2024)}-{rng.randint(1, 12):02d}-01"
            remain = rng.randint(1, 36)
            if arch != "ok":
                remain = rng.randint(1, 5)  # 预警/暴雷：租约将到期
            ly, lm = ym_add(OBS_END, remain)
            lease_end = f"{ym_str((ly, lm))}-01"
            stores.append({
                "store_id": sid, "merchant_id": mid,
                "store_name": name if s == 0 else f"{name}分店{s + 1}",
                "address": f"{CITY}市{district}某路{rng.randint(1, 999)}号",
                "district": district, "lease_start": lease_start,
                "lease_end": lease_end, "monthly_rent": rng.randint(8000, 60000),
                "area_sqm": rng.randint(40, 600), "opened_date": lease_start,
            })

        # 月度信号（时间序列）
        ss = base_ss
        rating = round(rng.uniform(4.3, 4.9), 1)
        for k, ym in enumerate(months):
            progress = k / (len(months) - 1)
            if arch == "ok":
                ss = max(2, base_ss + rng.randint(-1, 1))
                cc = rng.randint(0, 3)
                neg = round(rng.uniform(0.03, 0.15), 2)
                changed = 0
                dispute = 0
                rating = round(min(4.9, max(4.0, rating + rng.uniform(-0.05, 0.05))), 1)
                reviews = rng.randint(80, 220)
            elif arch == "warn":
                ss = max(2, int(base_ss * (1 - 0.25 * progress) + rng.randint(-1, 1)))
                cc = int(1 + 6 * progress) + rng.randint(0, 2)
                neg = round(min(0.6, 0.08 + 0.35 * progress + rng.uniform(-0.03, 0.03)), 2)
                changed = 1 if (k == len(months) - 2 and rng.random() < 0.5) else 0
                dispute = 1 if (k >= len(months) - 3 and rng.random() < 0.3) else 0
                rating = round(max(3.0, rating - 0.04 * progress), 1)
                reviews = rng.randint(60, 180)
            else:  # blow
                ss = max(0, int(base_ss * (1 - 0.7 * progress) + rng.randint(-1, 1)))
                cc = int(2 + 34 * progress) + rng.randint(0, 4)
                neg = round(min(0.85, 0.10 + 0.55 * progress + rng.uniform(-0.03, 0.03)), 2)
                changed = 1 if (k in (len(months) - 4, len(months) - 2)) else 0
                dispute = 1 if k >= len(months) - 3 else 0
                rating = round(max(2.4, rating - 0.06 * progress), 1)
                reviews = rng.randint(40, 150)
            signals.append({
                "merchant_id": mid, "month": ym_str(ym), "employees_ss": ss,
                "complaints_cnt": cc, "negative_ratio": neg,
                "legal_person_changed": changed, "rent_dispute": dispute,
                "avg_rating": rating, "review_cnt": reviews,
            })

        merchants.append({
            "merchant_id": mid, "name": name, "brand": brand, "category": cat,
            "reg_date": reg_date, "legal_person": legal, "reg_capital": reg_capital,
            "address": f"{CITY}市{district}某路{rng.randint(1, 999)}号",
            "district": district, "city": CITY, "status": status,
            "employees_ss": signals[-1]["employees_ss"],
            "last_change_date": last_change, "change_count_12m": change_count,
            "is_blowup": is_blowup, "blowup_date": blowup_date,
        })

        # 投诉
        for c in range(rng.randint(0, 8 if arch == "ok" else 30)):
            month = rng.choice(months if arch == "ok" else months[-6:])
            cat = rng.choice(COMPLAINT_CATS if arch != "ok" else COMPLAINT_CATS[:3])
            content = rng.choice([
                "办卡后想退款，商家一直拖延",
                "服务质量与宣传不符，要求退卡",
                "门店突然停业，联系不上负责人",
                "被强制消费，合同条款不合理",
                "预约经常约不上，体验很差",
            ])
            complaints.append({
                "complaint_id": f"C{c + 1:05d}{i:04d}",
                "merchant_id": mid, "store_id": rng.choice(store_ids),
                "date": f"{ym_str(month)}-{rng.randint(1, 28):02d}",
                "channel": rng.choice(CHANNELS), "category": cat,
                "amount": rng.choice([500, 1000, 2000, 3000, 5000, 8000]),
                "content": content,
            })

        # 司法
        n_jud = rng.randint(0, 1) if arch == "ok" else rng.randint(1, 4)
        for j in range(n_jud):
            typ = rng.choice(["裁判文书", "被执行人", "失信被执行", "限制高消费"]) if arch == "blow" \
                else rng.choice(["裁判文书", "被执行人"])
            judicial.append({
                "case_id": f"J-{i + 1:04d}-{j + 1}",
                "merchant_id": mid, "type": typ,
                "date": f"{ym_str(rng.choice(months))}-{rng.randint(1, 28):02d}",
                "amount": rng.choice([5000, 20000, 50000, 120000]),
                "role": rng.choice(["原告", "被告"]),
                "court": rng.choice(COURT),
            })

    # 关联关系：同品牌 / 同法人
    for brand, mids in brand_used.items():
        for a in range(len(mids)):
            for b in range(a + 1, len(mids)):
                if rng.random() < 0.7:
                    relations.append({"src_type": "merchant", "src_id": mids[a],
                                      "rel": "同品牌", "dst_type": "merchant", "dst_id": mids[b]})
    for i in range(0, n_merchants - 1, rng.randint(6, 12)):
        a = f"M{i + 1:04d}"
        b = f"M{min(n_merchants, i + rng.randint(2, 5)):04d}"
        relations.append({"src_type": "merchant", "src_id": a,
                          "rel": "同一法人", "dst_type": "merchant", "dst_id": b})

    # 储值卡（用于"本人关联"判断）
    for u in range(1, 21):
        uid = f"U{u:03d}"
        for _ in range(rng.randint(1, 3)):
            mid = rng.choice(merchants)["merchant_id"]
            st = next(s for s in stores if s["merchant_id"] == mid)
            amt = rng.choice([1000, 2000, 3000, 5000, 8000])
            cards.append({
                "card_id": f"PC-{u:03d}-{rng.randint(1000, 9999)}", "user_id": uid,
                "merchant_id": mid, "store_id": st["store_id"], "amount": amt,
                "buy_date": f"{ym_str(rng.choice(months))}-{rng.randint(1, 28):02d}",
                "expire_date": f"{ym_str(ym_add(OBS_END, rng.randint(1, 12)))}-01",
                "balance": int(amt * rng.uniform(0.1, 0.9)),
            })

    # 写文件
    _write(os.path.join(out_dir, "merchants.csv"), merchants)
    _write(os.path.join(out_dir, "stores.csv"), stores)
    _write(os.path.join(out_dir, "complaints.csv"), complaints)
    _write(os.path.join(out_dir, "judicial.csv"), judicial)
    _write(os.path.join(out_dir, "signals_monthly.csv"), signals)
    _write(os.path.join(out_dir, "relations.csv"), relations)
    _write(os.path.join(out_dir, "prepaid_cards.csv"), cards)

    print(f"[OK] 商户 {len(merchants)}（暴雷 {n_blow}）| 门店 {len(stores)} | "
          f"投诉 {len(complaints)} | 司法 {len(judicial)} | 信号 {len(signals)} | "
          f"关联 {len(relations)} | 储值卡 {len(cards)}")
    print(f"[OK] 输出目录：{os.path.abspath(out_dir)}")


def _write(path, rows):
    if not rows:
        open(path, "w", encoding="utf-8-sig", newline="").close()
        return
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--merchants", type=int, default=500)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=str, default="data/raw")
    a = ap.parse_args()
    gen(a.out, a.merchants, a.seed)
