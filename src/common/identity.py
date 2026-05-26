"""Identity provider group to workspace role mapping."""

import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional


class IdentityMappingError(ValueError):
    """Raised when an identity role mapping cannot be safely changed."""


@dataclass(frozen=True)
class IdentityGroup:
    external_id: Optional[str]
    display_name: str


@dataclass
class RoleMapping:
    external_group_id: str
    role: str
    display_name: Optional[str] = None
    repair_history: List[Dict[str, Any]] = field(default_factory=list)


class IdentityRoleMapper:
    """Maps IdP groups to workspace roles using immutable external IDs only."""

    def __init__(self, mappings: Iterable[RoleMapping]):
        self._mappings: Dict[str, RoleMapping] = {}
        for mapping in mappings:
            if not mapping.external_group_id:
                raise IdentityMappingError("external_group_id is required")
            self._mappings[mapping.external_group_id] = mapping

    def map_group(self, group: IdentityGroup) -> Optional[str]:
        if not group.external_id:
            return None
        mapping = self._mappings.get(group.external_id)
        if not mapping:
            return None
        return mapping.role

    def map_roles(self, groups: Iterable[IdentityGroup]) -> List[str]:
        roles: List[str] = []
        seen = set()
        for group in groups:
            role = self.map_group(group)
            if role and role not in seen:
                roles.append(role)
                seen.add(role)
        return roles

    def repair_mapping(
        self,
        old_external_id: str,
        new_external_id: str,
        approved_by: str,
        audit_metadata: Dict[str, Any],
        reason: str,
    ) -> RoleMapping:
        if old_external_id not in self._mappings:
            raise IdentityMappingError("old external group ID is not mapped")
        if not new_external_id:
            raise IdentityMappingError("new external group ID is required")
        if not approved_by.strip():
            raise IdentityMappingError("administrator approval is required")
        if not audit_metadata:
            raise IdentityMappingError("audit metadata is required")
        if (
            new_external_id != old_external_id
            and new_external_id in self._mappings
        ):
            raise IdentityMappingError(
                "new external group ID is already mapped"
            )

        mapping = self._mappings.pop(old_external_id)
        mapping.external_group_id = new_external_id
        mapping.repair_history.append(
            {
                "old_external_id": old_external_id,
                "new_external_id": new_external_id,
                "approved_by": approved_by,
                "reason": reason,
                "repaired_at": time.time(),
                "audit_metadata": dict(audit_metadata),
            }
        )
        self._mappings[new_external_id] = mapping
        return mapping
