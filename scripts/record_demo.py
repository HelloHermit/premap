"""录制 / 断网回放“模型说明”，保证现场断网也能演示。

    python scripts/record_demo.py --mode record            # 实时调用模型，把说明存进 demo/cassettes/（已录过的不重录）
    python scripts/record_demo.py --mode record --prune    # 录完删掉本次没用到的过时录制
    python scripts/record_demo.py --mode replay            # 禁止一切网络连接后回放，与录制时逐字比对

团队 Agent 本身不调用模型；只有它放行并算出分数的结果，界面才会请模型写说明。录制范围（演示时会点到的）：
五个演示用例；正常店、高危店、重名店在分析师、监管人员、管理员视角下的说明；越权用例切到分析师后的说明；
商户自查；辖区总览里打开 4 家高危店。
"""

import argparse
import json
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters import team_agent, views  # noqa: E402
from agent.explain import explain  # noqa: E402
from agent.llm import LLMClient, load_dotenv  # noqa: E402
from demo.cases import CASE_BY_KEY, DEMO_CASES  # noqa: E402
from src import store  # noqa: E402

CASSETTES = ROOT / "demo" / "cassettes"
TRANSCRIPT = ROOT / "demo" / "demo_transcript.json"   # 回放比对用的“标准答案”
PROFESSIONAL = ("analyst", "regulator", "admin")
HIGH_RISK = ("M0387", "M0215", "M0134", "M0140")


def demo_steps() -> list[dict]:
    steps = [{"group": f"演示用例·{c.title}", "kind": "agent", "role": c.role, "query": c.query, "related": list(c.related),
              "selection": c.choose} for c in DEMO_CASES]
    for key in ("normal", "high", "samename"):
        c = CASE_BY_KEY[key]
        steps += [{"group": f"切换角色·{c.title}", "kind": "agent", "role": r, "query": c.query, "related": [],
                   "selection": c.choose} for r in PROFESSIONAL]
    c = CASE_BY_KEY["privilege"]
    steps.append({"group": "越权用例·切到分析师", "kind": "agent", "role": "analyst", "query": c.query, "related": [], "selection": ""})
    steps += [{"group": "商户自查", "kind": "self", "role": "merchant", "query": "本店自查", "related": [m], "selection": m}
              for m in ("M0131", "M0134")]
    for mid in HIGH_RISK:
        name = store.merchant_index()[mid]["name"]
        steps += [{"group": "辖区总览·打开高危店", "kind": "agent", "role": r, "query": f"帮我看看{name}的风险", "related": [],
                   "selection": mid} for r in ("analyst", "regulator")]
    return steps


def run(mode: str) -> tuple[list[dict], list[str], set]:
    client = LLMClient(mode=mode, cassette_dir=CASSETTES)
    transcript, misses = [], []
    for step in demo_steps():
        if step["kind"] == "self":
            turn = views.self_view(step["role"], step["related"], step["selection"])
        else:
            turn = team_agent.run(step["query"], step["role"], step["related"], selection=step["selection"])
        turn = explain(turn, client)
        transcript.append({"group": step["group"], "role": step["role"], "query": step["query"], "status": turn.status,
                           "level": turn.report.level if turn.report else "", "score": turn.report.score if turn.report else None,
                           "explanation_status": turn.explanation_status, "explanation": turn.explanation, "answer": turn.answer})
        if turn.explanation_status == "missing":
            misses.append(f"{step['group']}（{step['role']}）")
    return transcript, misses, client.used


def block_network() -> None:
    def refuse(*_args, **_kwargs):
        raise OSError("断网检查：回放模式不允许联网")
    socket.socket.connect = refuse  # type: ignore[method-assign]
    socket.create_connection = refuse  # type: ignore[assignment]


def main() -> int:
    parser = argparse.ArgumentParser(description="录制 / 断网回放模型说明")
    parser.add_argument("--mode", choices=("record", "replay"), default="replay")
    parser.add_argument("--prune", action="store_true", help="录制后删除这次没用到的过时录制")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    if args.mode == "replay":
        block_network()
    transcript, misses, used = run(args.mode)
    corrected = [t for t in transcript if t["explanation_status"] == "corrected"]
    if args.mode == "record":
        CASSETTES.mkdir(parents=True, exist_ok=True)
        TRANSCRIPT.write_text(json.dumps(transcript, ensure_ascii=False, indent=1), encoding="utf-8")
        if args.prune:
            stale = [p for p in CASSETTES.glob("*.json") if p.stem not in used]
            for path in stale:
                path.unlink()
            print(f"清理过时录制 {len(stale)} 份")
        print(f"已跑 {len(transcript)} 步；录制目录共 {len(list(CASSETTES.glob('*.json')))} 份；"
              f"说明没通过校验 {len(corrected)} 条；未录到 {len(misses)} 条")
        return 1 if misses else 0
    saved = json.loads(TRANSCRIPT.read_text(encoding="utf-8")) if TRANSCRIPT.exists() else None
    same = saved == transcript
    print(f"断网回放 {len(transcript)} 步：{'与录制时逐字一致' if same else '与录制时不一致'}；回放未命中 {len(misses)} 处")
    for miss in misses:
        print("  未命中：", miss)
    return 0 if same and not misses else 1


if __name__ == "__main__":
    raise SystemExit(main())
