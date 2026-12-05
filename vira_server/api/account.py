"""Cross-module account export and deletion composition."""

from __future__ import annotations

from dataclasses import dataclass

from vira_server.agent.service import AgentService
from vira_server.devices.service import DeviceService
from vira_server.execution.store import ExecutionStore
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.integrations.store import NotificationStore
from vira_server.knowledge.service import KnowledgeService
from vira_server.security.service import SecurityService
from vira_server.tools.store import ToolCallStore


@dataclass(frozen=True)
class AccountService:
    identity: IdentityService
    knowledge: KnowledgeService
    devices: DeviceService
    agents: AgentService
    notifications: NotificationStore
    execution: ExecutionStore
    security: SecurityService
    tool_calls: ToolCallStore

    def export(self, user: UserPrincipal) -> dict:
        return {
            "identity": self.identity.export_identity_data(user.user_id),
            "knowledge": self.knowledge.export_user_data(user.user_id),
            "devices": self.devices.export_user_data(user.user_id),
            "agents": self.agents.export_user_data(user.user_id),
            "notifications": [
                item.model_dump()
                for item in self.notifications.list_for_user(user.user_id, limit=10000)
            ],
            "workspaces": [
                item.model_dump()
                for item in self.execution.workspaces_for_user(user.user_id, limit=10000)
            ],
        }

    def _delete_user_data(self, user_id: int) -> dict[str, int]:
        counts: dict[str, int] = {}
        counts.update(self.knowledge.delete_user_data(user_id))
        counts.update(self.devices.delete_user_data(user_id))
        counts.update(self.agents.delete_user_data(user_id))
        counts["notifications"] = self.notifications.delete_user_data(user_id)
        counts.update(self.execution.delete_user_data(user_id))
        counts.update(self.security.delete_user_data(user_id))
        counts["tool_calls"] = self.tool_calls.delete_user_data(user_id)
        return counts

    def delete(self, user: UserPrincipal) -> dict[str, int]:
        self.identity.ensure_account_deletion_allowed(user)
        counts = self._delete_user_data(user.user_id)
        counts.update(self.identity.purge_account(user.user_id))
        return counts

    def delete_user(self, actor: UserPrincipal, public_id: str) -> bool:
        record = self.identity.authorize_user_deletion(actor, public_id)
        if record is None:
            return False
        user_id = int(record["id"])
        self._delete_user_data(user_id)
        self.identity.purge_account(user_id)
        self.identity.store.record_audit(actor.user_id, "user.deleted", public_id)
        return True
