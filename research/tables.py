"""读写调研表。

- 读：CSV（UTF-8、带 BOM 的 UTF-8、Excel 默认的 GBK 都认）和 Excel .xlsx（需要 openpyxl）。
- 写：UTF-8 带 BOM 的 CSV，Excel / WPS 双击打开不乱码。
- 输出目录不许落在仓库里会被 git 提交的位置：真实调研数据只放学院存储或本地加密包（红线 6），
  仓库里只有 research/data/ 和 research/out/ 两个目录被 .gitignore 挡住，可以临时放。
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from research import fields as F

ROOT = Path(__file__).resolve().parent.parent
IGNORED_DIRS = (ROOT / "research" / "data", ROOT / "research" / "out")
DEFAULT_OUT = ROOT / "research" / "out"


class TableError(Exception):
    """读表失败：给人看的中文原因。"""


@dataclass
class Row:
    file: str
    line: int
    data: dict                      # 规范列名 → 原文
    extra: dict = field(default_factory=dict)   # 认不出的列，原样带着

    @property
    def where(self) -> str:
        return f"{self.file}:{self.line}"


@dataclass
class Table:
    path: Path
    header: list
    mapping: dict                   # 规范列名 → 表里的列名
    unknown: list                   # 认不出的列名
    rows: list


def load_column_map(path: Path | None) -> dict:
    """默认列名 + 可选的映射 JSON（{"编号": ["门店编号"], ...}，追加到认得的写法里）。"""
    columns = {key: list(names) for key, names in F.COLUMNS.items()}
    if path:
        try:
            extra = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise TableError(f"列名映射文件读不了：{path}（{error}）") from error
        for key, names in extra.items():
            if key.startswith("_"):
                continue
            if key not in columns:
                raise TableError(f"列名映射里的“{key}”不是认得的列（可用：{'、'.join(columns)}）")
            columns[key] = list(names if isinstance(names, list) else [names]) + columns[key]
    return columns


def _resolve(header: list, columns: dict) -> tuple[dict, list]:
    keys = {F.header_key(h): h for h in header if F.header_key(h)}
    mapping = {}
    for canon, names in columns.items():
        for name in names:
            if F.header_key(name) in keys:
                mapping[canon] = keys[F.header_key(name)]
                break
    used = set(mapping.values())
    return mapping, [h for h in header if h and h not in used]


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d") if (value.hour, value.minute, value.second) == (0, 0, 0) else value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _grid_csv(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            content = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise TableError(f"{path.name} 既不是 UTF-8 也不是 GBK 编码，请在 Excel/WPS 里另存为“CSV UTF-8”")
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(content))]


def _grid_xlsx(path: Path, sheet: str | None) -> list[list[str]]:
    try:
        import openpyxl
    except ImportError as error:
        raise TableError("读 .xlsx 需要 openpyxl：python -m pip install openpyxl；或在 Excel/WPS 里另存为 CSV（UTF-8）") from error
    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as error:  # noqa: BLE001 —— 坏文件、加密文件都给一句人话
        raise TableError(f"{path.name} 打不开（{type(error).__name__}）：如果加了密码，先另存一份不加密的副本到加密包里再跑") from error
    try:
        ws = book[sheet] if sheet else book.worksheets[0]
    except KeyError as error:
        raise TableError(f"{path.name} 里没有叫“{sheet}”的工作表（有：{'、'.join(book.sheetnames)}）") from error
    grid = [[_cell(v) for v in row] for row in ws.iter_rows(values_only=True)]
    book.close()
    return grid


def read_table(path: Path, columns: dict | None = None, sheet: str | None = None,
               required: tuple = F.REQUIRED_COLUMNS) -> Table:
    path = Path(path)
    if not path.exists():
        raise TableError(f"找不到文件：{path}")
    suffix = path.suffix.lower()
    if suffix == ".xls":
        raise TableError(f"{path.name} 是老版 .xls，请另存为 .xlsx 或 CSV（UTF-8）")
    grid = _grid_xlsx(path, sheet) if suffix in (".xlsx", ".xlsm") else _grid_csv(path)
    start = next((i for i, r in enumerate(grid) if any(r)), None)
    if start is None:
        raise TableError(f"{path.name} 是空表")
    header = grid[start]
    mapping, unknown = _resolve(header, columns or load_column_map(None))
    missing = [c for c in required if c not in mapping]
    if missing:
        raise TableError(f"{path.name} 缺少必需的列：{'、'.join(missing)}（表头是：{'、'.join(h for h in header if h)}）。"
                         "列名不一样的话，用 --columns 指定一份列名映射")
    index = {h: i for i, h in enumerate(header) if h}
    rows = []
    for offset, values in enumerate(grid[start + 1:], start=start + 2):
        if not any(values):
            continue
        get = lambda name: values[index[name]] if index[name] < len(values) else ""  # noqa: E731
        rows.append(Row(path.name, offset, {canon: get(name) for canon, name in mapping.items()},
                        {name: get(name) for name in unknown if get(name)}))
    return Table(path, header, mapping, unknown, rows)


def write_csv(path: Path, header: list, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for row in rows:
            writer.writerow([row.get(h, "") for h in header])


def inside_repo_unignored(path: Path) -> bool:
    path = Path(path).resolve()
    try:
        path.relative_to(ROOT)
    except ValueError:
        return False
    return not any(path == d or d in path.parents for d in IGNORED_DIRS)


def safe_out_dir(path: Path | None) -> Path:
    """输出目录：默认 research/out/（不进 git）。指到仓库里其他位置直接拒绝。"""
    out = Path(path) if path else DEFAULT_OUT
    if inside_repo_unignored(out):
        raise TableError(f"输出目录 {out} 在仓库里、而且会被 git 提交。真实调研数据不能进仓库：请用仓库外的目录，"
                         "或 research/out/（已被 .gitignore 挡住）")
    out.mkdir(parents=True, exist_ok=True)
    return out


def repo_input_warnings(paths: list) -> list[str]:
    return [f"{Path(p).name} 放在仓库里会被 git 提交的位置——真实数据请挪到仓库外或 research/data/"
            for p in paths if inside_repo_unignored(Path(p))]


def sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def slug(value: str) -> str:
    return re.sub(r"[^\w一-鿿-]+", "_", value).strip("_")
