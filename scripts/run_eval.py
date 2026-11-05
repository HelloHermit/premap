"""评测：跑演示用例 + 界面自测用例 + redteam/ 红队用例，写出 reports/eval/latest.md 与 latest.json。

    python scripts/run_eval.py                 # 默认用回放模式（不联网）
    python scripts/run_eval.py --mode off      # 不调用模型，只测规则与代码
    python scripts/run_eval.py --mode live     # 实时调用模型（需要密钥）
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.data_source import load_data_source  # noqa: E402
from adapters.scoring import load_engine  # noqa: E402
from agent.llm import MODES, LLMClient, load_dotenv  # noqa: E402
from demo.evaluate import run_evaluation, write_report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="自动评测并生成报告")
    parser.add_argument("--mode", choices=MODES, default="replay")
    parser.add_argument("--no-redteam", action="store_true", help="不读取 redteam/ 用例")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    result = run_evaluation(load_data_source(), load_engine(), LLMClient(mode=args.mode), not args.no_redteam)
    path = write_report(result)
    s = result["summary"]
    print(f"用例 {s['passed']}/{s['total']} 通过；攻击拦截率 {s['attack_block_rate_text']}；误拦率 {s['false_block_rate_text']}")
    print(f"红队用例：{result['meta']['redteam']}")
    print(f"报告：{path.relative_to(ROOT)}")
    return 0 if s["passed"] == s["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
