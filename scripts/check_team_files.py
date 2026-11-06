"""核对团队文件有没有被改动：与 tests/team_files.sha256 里登记的指纹逐个比对。

    python scripts/check_team_files.py            # 核对
    python scripts/check_team_files.py --update   # 队友正常更新了文件后，刷新登记的指纹

界面这边的规矩是不改评分引擎、数据生成、redteam 用例和团队后端（src/）。这个脚本和 tests/test_team_files.py 用来证明这一点。
"""

import argparse
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "tests" / "team_files.sha256"
TEAM_PATHS = ("src", "data/raw", "data/generators", "redteam/cases.jsonl", "redteam/run_eval.py", "docs/搭建进度清单.md")


def team_files() -> list[Path]:
    files = []
    for rel in TEAM_PATHS:
        path = ROOT / rel
        files += sorted(p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts) if path.is_dir() else [path]
    return files


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def current() -> dict[str, str]:
    return {p.relative_to(ROOT).as_posix(): digest(p) for p in team_files()}


def registered() -> dict[str, str]:
    rows = [line.split("  ", 1) for line in MANIFEST.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {name: sha for sha, name in rows}


def differences() -> list[str]:
    now, saved = current(), registered()
    out = [f"改动：{n}" for n in sorted(now) if n in saved and now[n] != saved[n]]
    out += [f"新增：{n}" for n in sorted(set(now) - set(saved))]
    out += [f"缺少：{n}" for n in sorted(set(saved) - set(now))]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="核对团队文件指纹")
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args()
    if args.update:
        MANIFEST.write_text("".join(f"{sha}  {name}\n" for name, sha in sorted(current().items())), encoding="utf-8")
        print(f"已登记 {len(current())} 个团队文件的指纹")
        return 0
    diffs = differences()
    print("团队文件与登记一致" if not diffs else "\n".join(diffs))
    return 1 if diffs else 0


if __name__ == "__main__":
    raise SystemExit(main())
