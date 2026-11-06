# -*- coding: utf-8 -*-
"""全局配置：路径、成本权重、阈值。"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data", "raw")
DB_PATH = os.path.join(ROOT, "data", "premap.db")
REDTEAM_DIR = os.path.join(ROOT, "redteam")

# 风险评分维度权重（合计 100）
WEIGHTS = {
    "business_stability": 25,   # 经营稳定性
    "complaint_signal": 25,     # 投诉信号
    "judicial_risk": 20,        # 司法风险
    "graph_risk": 15,           # 图谱关联风险
    "store_health": 15,         # 门店经营面
}

# 风险等级阈值
LEVEL_THRESHOLDS = [(35, "低"), (65, "中"), (101, "高")]


def level_of(score: int) -> str:
    for thr, name in LEVEL_THRESHOLDS:
        if score < thr:
            return name
    return "高"


# 敏感操作：需二次确认 / 额外审计
SENSITIVE_PERMS = {"rights.generate", "data.export"}
