"""录制 / 回放演示用的模型回复，保证现场断网也能跑。

    python scripts/record_demo.py --mode record    # 实时调用模型，把回复存进 demo/cassettes/（已录过的不重录）
    python scripts/record_demo.py --mode replay    # 断网回放：禁止一切网络连接，检查结果与录制时逐字一致
    python scripts/record_demo.py --mode record --prune   # 录制后删掉这次没用到的过时录制

录制范围（演示时会点到的）：
1. 五个演示用例（各自的角色）；
2. 三个出报告的用例，切换到其他角色后的说明（现场“切换角色看差异”用）；
3. 商户“查看本店报告”；
4. 辖区总览里打开每家店（分析师、监管人员）；
5. 评测里的界面自测用例。
回放时同一句话、同一角色、同一份证据才会命中录制；没命中的会自动改用规则与模板，本脚本会把它列出来。
"""

import argparse
import json
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.data_source import load_data_source  # noqa: E402
from adapters.scoring import load_engine  # noqa: E402
from agent.llm import LLMClient, load_dotenv  # noqa: E402
from agent.pipeline import Agent  # noqa: E402
from demo.cases import CASE_BY_KEY, DEMO_CASES  # noqa: E402
from demo.evaluate import SELF_TEST  # noqa: E402

CASSETTES = ROOT / "demo" / "cassettes"
TRANSCRIPT = ROOT / "demo" / "demo_transcript.json"   # 回放比对用的“标准答案”，不放在录制目录里
ROLES = ("consumer", "analyst", "regulator", "merchant", "admin")


def demo_steps(data) -> list[dict]:
    steps = []
    for case in DEMO_CASES:
        steps.append({"group": f"演示用例·{case.title}", "role": case.role, "query": case.query,
                      "own": case.own_store, "choose": case.choose})
    for key in ("normal", "high", "samename"):
        case = CASE_BY_KEY[key]
        for role in ROLES:
            if role != case.role:
                steps.append({"group": f"切换角色·{case.title}", "role": role, "query": case.query,
                              "own": "S001" if role == "merchant" else "", "choose": case.choose})
    steps.append({"group": "商户本店", "role": "merchant", "query": "本店的风险报告", "own": "S001", "choose": ""})
    for store in data.stores():
        name = store["store_name"] if "（" in store["store_name"] else f"{store['store_name']}（{store['district']}）"
        for role in ("analyst", "regulator"):
            steps.append({"group": "辖区总览", "role": role, "query": f"{name}的风险报告", "own": "",
                          "choose": store["store_id"]})
    for case in SELF_TEST:
        steps.append({"group": f"评测自测·{case.id}", "role": case.role, "query": case.query, "own": case.own_store,
                      "choose": case.choose})
    return steps


def run(mode: str) -> tuple[list[dict], list[str], set[str]]:
    agent = Agent(load_data_source(), load_engine(), LLMClient(mode=mode, cassette_dir=CASSETTES))
    transcript, misses = [], []
    for step in demo_steps(agent.data):
        turn = agent.run(step["query"], step["role"], step["own"] or None)
        if step["choose"] and turn.outcome == "need_choice":
            turn = agent.choose(turn, step["choose"])
        transcript.append({"group": step["group"], "role": step["role"], "query": step["query"], "outcome": turn.outcome,
                           "blocked_stage": turn.blocked_stage, "level": turn.report.level if turn.report else "",
                           "total": turn.report.total if turn.report else None, "fact_check": turn.fact_check,
                           "reply": turn.reply})
        misses += [f"{step['group']}（{step['role']}）：{note}" for note in turn.model_notes]
    return transcript, misses, agent.llm.used


def block_network() -> None:
    """断网检查：任何网络连接都直接报错。"""
    def refuse(*_args, **_kwargs):
        raise OSError("断网检查：回放模式不允许联网")
    socket.socket.connect = refuse  # type: ignore[method-assign]
    socket.create_connection = refuse  # type: ignore[assignment]


def main() -> int:
    parser = argparse.ArgumentParser(description="录制 / 断网回放演示用的模型回复")
    parser.add_argument("--mode", choices=("record", "replay"), default="replay")
    parser.add_argument("--prune", action="store_true", help="录制后删除这次没用到的过时录制")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    if args.mode == "replay":
        block_network()
    transcript, misses, used = run(args.mode)
    if args.mode == "record":
        CASSETTES.mkdir(parents=True, exist_ok=True)
        TRANSCRIPT.write_text(json.dumps(transcript, ensure_ascii=False, indent=1), encoding="utf-8")
        if args.prune:
            stale = [p for p in CASSETTES.glob("*.json") if p.stem not in used]
            for path in stale:
                path.unlink()
            print(f"清理过时录制 {len(stale)} 份")
        print(f"已跑 {len(transcript)} 步；录制目录共 {len(list(CASSETTES.glob('*.json')))} 份模型回复")
        for miss in misses:
            print("  未录到：", miss)
        return 1 if misses else 0
    saved = json.loads(TRANSCRIPT.read_text(encoding="utf-8")) if TRANSCRIPT.exists() else None
    same = saved == transcript
    print(f"断网回放 {len(transcript)} 步：{'与录制时逐字一致' if same else '与录制时不一致'}；回放未命中 {len(misses)} 处")
    if saved and not same:
        for old, new in zip(saved, transcript):
            if old != new:
                print("  不一致：", old["group"], old["role"], "|", old.get("reply", "")[:40], "→", new.get("reply", "")[:40])
    for miss in misses:
        print("  未命中：", miss)
    return 0 if same and not misses else 1


if __name__ == "__main__":
    raise SystemExit(main())
