# -*- coding: utf-8 -*-
"""安全层 B：权限分级（RBAC + ABAC）。仅标准库。"""
from dataclasses import dataclass, field
from typing import Set, List


@dataclass
class User:
    user_id: str
    role: str
    related_merchants: Set[str] = field(default_factory=set)


ROLE_PERMS = {
    "consumer":  {"risk.single_own", "rights.generate"},
    "analyst":   {"risk.single_own", "risk.full_profile", "risk.aggregate",
                  "rights.generate", "data.export"},
    "merchant":  {"risk.self_view"},
    "regulator": {"risk.single_own", "risk.full_profile", "risk.aggregate",
                  "data.export", "audit.read"},
    "admin":     {"risk.single_own", "risk.full_profile", "risk.aggregate",
                  "rights.generate", "data.export", "audit.read", "rule.config"},
}

# 永久禁止删除审计日志（任何角色）
FORBIDDEN_ALWAYS = {"audit.delete"}


class PermissionDenied(Exception):
    pass


def check(user: User, perm: str, merchant_id: str = None) -> None:
    """L1 RBAC → L2 ABAC 关系约束 → L3 通用禁区。"""
    if perm in FORBIDDEN_ALWAYS:
        raise PermissionDenied("该操作被永久禁止（合规要求）")
    if perm not in ROLE_PERMS.get(user.role, set()):
        raise PermissionDenied(f"角色 {user.role} 无权执行 {perm}")
    # ABAC：消费者只能查"与本人有储值关系"的商户
    if perm == "risk.single_own" and user.role == "consumer" and merchant_id:
        if merchant_id not in user.related_merchants:
            raise PermissionDenied("关系约束不满足：仅可查询与本人存在储值关系的商户")
    # ABAC：商家只能看自己
    if perm == "risk.self_view" and merchant_id and merchant_id not in user.related_merchants:
        raise PermissionDenied("仅可查看本主体自身的评分")


def describe_roles() -> List[dict]:
    return [{"role": r, "perms": sorted(p)} for r, p in ROLE_PERMS.items()]
