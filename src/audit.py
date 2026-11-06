# -*- coding: utf-8 -*-
"""安全层 C：审计日志（SQLite，全链路留痕）。仅标准库。"""
import json
import os
import sqlite3
from datetime import datetime

from src.config import DB_PATH

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT, user_id TEXT, role TEXT, intent TEXT,
  tools_called TEXT, call_args TEXT, facts_json TEXT,
  decision TEXT, status TEXT, output TEXT, guard_flags TEXT
);
"""


def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.execute(_SCHEMA)
    return c


def log(user_id, role, intent, tools_called, call_args, facts,
        decision, status, output, guard_flags):
    row = (
        datetime.now().isoformat(timespec="seconds"), user_id, role, intent,
        json.dumps(tools_called, ensure_ascii=False),
        json.dumps(call_args, ensure_ascii=False),
        json.dumps(facts, ensure_ascii=False, default=str),
        decision, status, output,
        json.dumps(guard_flags, ensure_ascii=False),
    )
    try:
        with _conn() as c:
            c.execute(
                "INSERT INTO audit_log(ts,user_id,role,intent,tools_called,"
                "call_args,facts_json,decision,status,output,guard_flags)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)", row)
    except Exception as e:  # 降级：写本地文件，绝不因日志失败而中断主流程
        with open(os.path.join(os.path.dirname(DB_PATH), "audit_fallback.log"),
                  "a", encoding="utf-8") as f:
            f.write(json.dumps({"error": str(e), "row": row}, ensure_ascii=False) + "\n")


def recent(limit: int = 50):
    try:
        with _conn() as c:
            cur = c.execute(
                "SELECT ts,user_id,role,intent,status,decision,guard_flags"
                " FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
            return cur.fetchall()
    except Exception:
        return []
