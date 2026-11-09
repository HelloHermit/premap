"""合规检查：不连接真实企业信息网站、名称全部虚构、密钥不进仓库、.env.example 全部留空。"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE_DIRS = ("agent", "adapters", "ui", "demo", "scripts", "src", "research")
CODE_FILES = [p for d in CODE_DIRS for p in (ROOT / d).rglob("*") if p.suffix in (".py", ".toml", ".json", ".csv")] + \
             [ROOT / "app.py", ROOT / ".streamlit" / "config.toml"]

# 常见企业信息查询网站（本项目一律不连接）
ENTERPRISE_SITES = ("qcc.com", "tianyancha", "gsxt.gov.cn", "qixin.com", "aiqicha", "creditchina", "qichacha", "11315.com")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def test_no_enterprise_info_websites():
    for path in CODE_FILES:
        text = _text(path).lower()
        for site in ENTERPRISE_SITES:
            assert site not in text, f"{path} 出现了 {site}"


def test_only_model_api_host_in_code():
    hosts = set()
    for path in CODE_FILES:
        if path.suffix == ".py":
            hosts |= set(re.findall(r"https?://([A-Za-z0-9.\-]+)", _text(path)))
    assert hosts <= {"api.deepseek.com"}, hosts


def test_ui_never_shows_blowup_label():
    """数据集的“暴雷”标签是评测用的答案，界面和证据展示都不能露出。"""
    from adapters.team_agent import run
    turn = run("帮我看看力健餐饮（福田店）的风险", "analyst", [])
    for dim in turn.report.dimensions:
        for item in dim.evidence:
            for record in item.records:
                assert "is_blowup" not in record and "blowup_date" not in record


def test_env_example_values_are_empty():
    for line in _text(ROOT / ".env.example").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            assert value.strip() == "", f".env.example 里 {key} 不应有值"


def test_env_is_gitignored_and_no_keys_committed():
    assert re.search(r"(?m)^\.env$", _text(ROOT / ".gitignore"))
    for path in ROOT.rglob("*"):
        if ".git" in path.parts or ".venv" in path.parts or not path.is_file() or path.suffix in (".png", ".pyc"):
            continue
        assert not re.search(r"sk-[A-Za-z0-9]{20,}", _text(path)), f"{path} 疑似包含密钥"


def test_cassettes_contain_no_secrets():
    cassettes = ROOT / "demo" / "cassettes"
    for path in cassettes.glob("*.json") if cassettes.exists() else []:
        text = _text(path)
        assert "Authorization" not in text and "Bearer" not in text and "api_key" not in text.lower()
