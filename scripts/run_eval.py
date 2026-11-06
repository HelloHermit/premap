"""评测：赵涌的 34 条红队用例（调他的原脚本）+ 插桩一致性 + 五个演示用例，写出 reports/eval/latest.md。

    python scripts/run_eval.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from demo.evaluate import run_evaluation, write_report  # noqa: E402


def main() -> int:
    result = run_evaluation()
    path = write_report(result)
    s = result["summary"]
    print(f"红队用例（赵涌原脚本）：{s['redteam_text']} 通过；注入抵抗率 {s['injection_rate']}；未授权执行 {s['unauthorized']} 例")
    print(f"插桩版与团队原版逐条一致：{s['fidelity_text']}；演示用例：{s['demo_text']}")
    print(f"报告：{path.relative_to(ROOT)}")
    return 0 if s["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
