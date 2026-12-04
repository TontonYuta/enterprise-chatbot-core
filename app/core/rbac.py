"""Declarative Role-Based Access Control (RBAC) Engine for Enterprise Chatbot Core."""
from __future__ import annotations

from typing import Dict, List, Optional

from app.core.schemas import RolePolicyConfig, TabRouteConfig

_ADMIN_ROLES = {"admin", "director", "superadmin"}


class RbacPolicyEngine:
    """Evaluates tab, action, and tool permissions declared in DomainPluginConfig.rbac_policies."""

    def __init__(self, policies: Optional[Dict[str, RolePolicyConfig]] = None) -> None:
        self.policies: Dict[str, RolePolicyConfig] = {
            k.strip().lower(): v for k, v in (policies or {}).items() if k and k.strip()
        }

    def _policy_for(self, role: str) -> Optional[RolePolicyConfig]:
        clean = (role or "staff").strip().lower()
        return self.policies.get(clean)

    def _matches(self, allowed: List[str], target: str) -> bool:
        return "*" in allowed or target in allowed

    def can_access_tab(self, role: str, tab_id: str) -> bool:
        clean = (role or "staff").strip().lower()
        if clean in _ADMIN_ROLES or not self.policies:
            return True
        policy = self._policy_for(clean)
        if policy is None:
            return False
        return self._matches(policy.allowed_tabs, tab_id)

    def can_execute_action(self, role: str, action: str) -> bool:
        clean = (role or "staff").strip().lower()
        if clean in _ADMIN_ROLES or not self.policies:
            return True
        policy = self._policy_for(clean)
        if policy is None:
            return False
        return self._matches(policy.allowed_actions, action)

    def can_use_tool(self, role: str, tool_name: str) -> bool:
        clean = (role or "staff").strip().lower()
        if clean in _ADMIN_ROLES or not self.policies:
            return True
        policy = self._policy_for(clean)
        if policy is None:
            return False
        return self._matches(policy.allowed_tools, tool_name)

    def filter_tabs(self, role: str, tabs: List[TabRouteConfig]) -> List[TabRouteConfig]:
        return [tab for tab in tabs if self.can_access_tab(role, tab.tab_id)]

    def describe_role(self, role: str, all_tabs: List[TabRouteConfig], all_tools: List[str]) -> Dict[str, object]:
        clean = (role or "staff").strip().lower()
        allowed_tabs = [t.tab_id for t in self.filter_tabs(clean, all_tabs)]
        allowed_tools = [t for t in all_tools if self.can_use_tool(clean, t)]
        policy = self._policy_for(clean)
        allowed_actions = ["*"] if (clean in _ADMIN_ROLES or not self.policies) else list(policy.allowed_actions if policy else [])
        return {
            "role": clean,
            "enforced": bool(self.policies),
            "allowed_tabs": allowed_tabs,
            "allowed_actions": allowed_actions,
            "allowed_tools": allowed_tools,
        }
