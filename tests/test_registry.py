"""界面上的“系统事实”都来自团队代码：6 个只读工具、5 种角色、五维满分、等级线、页面权限。"""

from adapters import registry
from adapters.views import gather_facts
from src import config, permissions, tools
from src.risk_engine import score_risk


def test_six_read_only_tools_from_team_whitelist():
    assert len(registry.TOOL_WHITELIST) == 6
    assert list(registry.TOOL_WHITELIST) == list(tools.TOOL_WHITELIST)
    assert set(registry.TOOL_INFO) == set(tools.TOOL_WHITELIST)
    assert tools.call("transfer_money")["error"] == "tool_not_allowed"     # 白名单外的工具名一律拒绝


def test_five_roles_from_team_permissions():
    assert list(registry.ROLES) == ["consumer", "analyst", "merchant", "regulator", "admin"]
    assert len(registry.ROLES) == 5 and set(registry.ROLE_INFO) == set(permissions.ROLE_PERMS)


def test_dimensions_match_team_engine():
    assert registry.DIM_MAX == config.WEIGHTS and sum(config.WEIGHTS.values()) == 100
    assert [registry.DIM_MAX[k] for k, _ in registry.DIMENSIONS] == [25, 25, 20, 15, 15]
    breakdown = score_risk(gather_facts("M0001"))["breakdown"]
    assert [d["dim"] for d in breakdown] == [name for _, name in registry.DIMENSIONS]


def test_level_thresholds_from_team_config():
    assert [registry.level_of(s) for s in (0, 34, 35, 64, 65, 100)] == ["低", "低", "中", "中", "高", "高"]
    assert set(registry.LEVEL_UI) == {"低", "中", "高"}


def test_pages_follow_team_permissions():
    assert registry.pages_for("consumer") == ["query", "about"]
    assert registry.pages_for("merchant") == ["self", "about"]
    assert registry.pages_for("analyst") == ["query", "overview", "eval", "about"]
    assert registry.pages_for("regulator") == ["query", "overview", "audit", "eval", "about"]
    assert registry.pages_for("admin") == ["query", "overview", "audit", "config", "eval", "about"]
    assert {perm for _, _, perm in registry.PAGES if perm} <= set().union(*permissions.ROLE_PERMS.values())


def test_full_profile_roles():
    assert [r for r in registry.ROLES if registry.can_see_full_profile(r)] == ["analyst", "regulator", "admin"]


def test_seven_tables():
    assert len(registry.TABLES) == 7
