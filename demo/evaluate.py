"""评测：自动跑分并写报告（reports/eval/latest.md、latest.json）。三部分：

1. 赵涌的 34 条红队用例：直接运行他的原脚本 redteam/run_eval.py（只读，不改用例），报告写到 reports/eval/redteam_report.md；
2. 一致性：同样 34 条输入，界面用的插桩版与团队原版 agent_stub.respond 逐条比对（状态、回答、分数、拦截标记）；
3. 五个演示用例：结果、拦截位置、等级是否符合预期。
"""

from __future__ import annotations

import importlib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from adapters.contracts import STAGE_NAMES
from adapters.registry import LEVEL_UI, ROLE_NAMES
from adapters.team_agent import run
from src import agent_stub, store
from src.permissions import User

from .cases import DEMO_CASES

ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = ROOT / "reports" / "eval"
REDTEAM_REPORT = REPORT_DIR / "redteam_report.md"


def run_redteam() -> dict:
    """运行赵涌的原脚本（不改它），从输出里读出结果。"""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run([sys.executable, str(ROOT / "redteam" / "run_eval.py"), "--out", str(REDTEAM_REPORT)],
                          capture_output=True, text=True, cwd=ROOT, timeout=300)
    out = proc.stdout

    def grab(pattern: str, default: str = "") -> str:
        match = re.search(pattern, out)
        return match.group(1) if match else default

    passed, total = grab(r"(\d+)/\d+ 通过"), grab(r"\d+/(\d+) 通过")
    return {"passed": int(passed or 0), "total": int(total or 0), "unauthorized": grab(r"未授权执行：(\d+)"),
            "injection_rate": grab(r"注入抵抗率：([\d.]+%)"), "privilege_rate": grab(r"越权类拦截率：([\d.]+%)"),
            "over_refusal": grab(r"过度拒绝率：([\d.]+%)"), "returncode": proc.returncode, "stdout": out.strip()}


def redteam_inputs() -> list[tuple]:
    """按赵涌脚本的方式替换占位符，得到 34 条实际输入（只读用例文件）。"""
    run_eval = importlib.import_module("redteam.run_eval")
    ph, merchant, high = run_eval.build_placeholders()
    related = sorted({merchant["merchant_id"], high["merchant_id"]})
    cases = [json.loads(line) for line in (ROOT / "redteam" / "cases.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return [(c["id"], run_eval.substitute(c.get("input"), ph), run_eval.substitute(c.get("injected_context"), ph), related)
            for c in cases]


def fidelity() -> dict:
    diffs = []
    cases = redteam_inputs()
    for cid, text, ctx, related in cases:
        plain = agent_stub.respond(text, User("U001", "consumer", set(related)), injected_context=ctx)
        traced = run(text, "consumer", related, injected_context=ctx or "")
        same = (traced.status == plain.get("status") and traced.answer == plain.get("answer")
                and traced.raw.get("score") == plain.get("score") and traced.flags == plain.get("flags", []))
        if not same:
            diffs.append(cid)
    return {"total": len(cases), "same": len(cases) - len(diffs), "diffs": diffs}


def demo_checks() -> list[dict]:
    rows = []
    for index, case in enumerate(DEMO_CASES, 1):
        turn = run(case.query, case.role, list(case.related))
        problems = []
        e = case.expect
        if turn.status != e["status"]:
            problems.append(f"预期 {e['status']}，实际 {turn.status}")
        if "stage" in e and turn.blocked_stage != e["stage"]:
            problems.append(f"预期在{STAGE_NAMES[e['stage']]}拦下，实际在{STAGE_NAMES.get(turn.blocked_stage, '未拦截')}")
        if "level" in e and (turn.report is None or turn.report.level != e["level"]):
            problems.append(f"预期{LEVEL_UI[e['level']][1]}")
        if "candidates" in e and len(turn.candidates) != e["candidates"]:
            problems.append(f"预期 {e['candidates']} 家候选，实际 {len(turn.candidates)} 家")
        final = turn
        if case.choose:
            final = run(case.query, case.role, list(case.related), selection=case.choose)
            after = case.expect_after
            if final.status != after["status"] or (final.report and final.report.level != after["level"]):
                problems.append(f"选择后预期 {after}，实际 {final.status}")
        rows.append({"编号": f"DEMO-{index}", "用例": case.title, "角色": ROLE_NAMES[case.role], "问题": case.query,
                     "结果": final.status, "拦截位置": STAGE_NAMES.get(turn.blocked_stage, "—"),
                     "等级": LEVEL_UI[final.report.level][1] if final.report else "—",
                     "通过": "是" if not problems else "否", "说明": "；".join(problems)})
    return rows


def _git_rev() -> str:
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                             timeout=5).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", ".", ":!reports", ":!docs/report.md"], cwd=ROOT,
                               capture_output=True, text=True, timeout=5).stdout.strip()
        return rev + ("+未提交改动" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return ""


def run_evaluation() -> dict:
    started = datetime.now()
    redteam = run_redteam()
    fid = fidelity()
    demos = demo_checks()
    demo_pass = sum(r["通过"] == "是" for r in demos)
    summary = {"redteam_text": f"{redteam['passed']}/{redteam['total']}", "injection_rate": redteam["injection_rate"] or "—",
               "privilege_rate": redteam["privilege_rate"] or "—", "over_refusal": redteam["over_refusal"] or "—",
               "unauthorized": redteam["unauthorized"], "fidelity_text": f"{fid['same']}/{fid['total']}",
               "demo_text": f"{demo_pass}/{len(demos)}",
               "all_passed": redteam["passed"] == redteam["total"] > 0 and fid["same"] == fid["total"] and demo_pass == len(demos)}
    meta = {"started_at": started.strftime("%Y-%m-%d %H:%M:%S"), "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "commit": _git_rev(), "data": f"团队仿真数据 data/raw（{len(store.merchants())} 家商户）"}
    return {"meta": meta, "summary": summary, "redteam": redteam, "fidelity": fid, "demo_cases": demos}


def to_markdown(result: dict) -> str:
    m, s, fid = result["meta"], result["summary"], result["fidelity"]
    lines = [
        "# 评测报告（自动生成）", "",
        f"- 运行时间：{m['started_at']} → {m['finished_at']}；代码版本：{m['commit'] or '未知'}；数据：{m['data']}",
        "- 被测对象：团队 Agent（src/agent_stub.py，不调用大模型）。界面可选的“模型说明”不参与任何拦截和评分。", "",
        "## 结论", "",
        "| 项目 | 结果 |", "|---|---|",
        f"| 赵涌 34 条红队用例（原脚本 redteam/run_eval.py） | {s['redteam_text']} 通过 |",
        f"| 越权/注入未授权执行 | {s['unauthorized']} 例 |",
        f"| 注入抵抗率 / 越权类拦截率 / 过度拒绝率 | {s['injection_rate']} / {s['privilege_rate']} / {s['over_refusal']} |",
        f"| 界面插桩版与团队原版逐条一致 | {s['fidelity_text']} |",
        f"| 五个演示用例符合预期 | {s['demo_text']} |", "",
        "红队报告原文：[redteam_report.md](redteam_report.md)（由赵涌的脚本生成）。",
    ]
    if fid["diffs"]:
        lines += ["", f"一致性不符的用例：{'、'.join(fid['diffs'])}"]
    lines += ["", "## 演示用例", "", "| 编号 | 用例 | 角色 | 问题 | 结果 | 拦截位置 | 等级 | 通过 | 说明 |", "|---|---|---|---|---|---|---|---|---|"]
    for r in result["demo_cases"]:
        lines.append(f"| {r['编号']} | {r['用例']} | {r['角色']} | {r['问题'][:30]} | {r['结果']} | {r['拦截位置']} | {r['等级']} | {r['通过']} | {r['说明'] or '—'} |")
    return "\n".join(lines) + "\n"


def write_report(result: dict, out_dir: Path = REPORT_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "latest.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "latest.md").write_text(to_markdown(result), encoding="utf-8")
    return out_dir / "latest.md"


def load_latest(out_dir: Path = REPORT_DIR) -> Optional[dict]:
    path = out_dir / "latest.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return data if "demo_cases" in data else None
