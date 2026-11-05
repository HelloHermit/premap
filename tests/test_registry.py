"""登记表与分工表一致：6 个只读工具、5 种角色、五维满分 25/25/20/15/15、等级线 <35 / 35–64 / ≥65。"""

from agent import registry
from agent.registry import DIMENSIONS, LEVEL_HIGH, LEVEL_LOW, LEVEL_MEDIUM, PERMISSIONS, ROLES, TOOLS, level_of


def test_six_read_only_tools():
    assert len(TOOLS) == 6
    assert all(t.read_only for t in TOOLS)
    assert len({t.name for t in TOOLS}) == 6


def test_five_roles():
    assert [key for key, _, _ in ROLES] == ["consumer", "analyst", "regulator", "merchant", "admin"]


def test_dimensions_and_weights():
    assert [(k, n, p) for k, n, p in DIMENSIONS] == [
        ("stability", "经营稳定性", 25), ("complaints", "投诉信号", 25), ("judicial", "司法风险", 20),
        ("graph", "图谱关联", 15), ("store", "门店经营面", 15)]
    assert sum(p for _, _, p in DIMENSIONS) == 100


def test_level_thresholds():
    assert level_of(0) == LEVEL_LOW
    assert level_of(34) == LEVEL_LOW
    assert level_of(34.9) == LEVEL_LOW
    assert level_of(35) == LEVEL_MEDIUM
    assert level_of(64) == LEVEL_MEDIUM
    assert level_of(64.9) == LEVEL_MEDIUM
    assert level_of(65) == LEVEL_HIGH
    assert level_of(100) == LEVEL_HIGH


def test_permission_matrix_covers_every_role_and_tool():
    for role, _, _ in ROLES:
        assert set(PERMISSIONS[role]) == {t.name for t in TOOLS}
    # 每个维度都有且只有一个对应工具
    assert set(registry.TOOL_FOR_DIMENSION) == {k for k, _, _ in DIMENSIONS}


def test_every_role_has_pages_and_view_policy():
    for role, _, _ in ROLES:
        assert "query" in registry.ROLE_PAGES[role]
        assert role in registry.ROLE_VIEW


def test_seven_tables():
    assert len(registry.TABLES) == 7
