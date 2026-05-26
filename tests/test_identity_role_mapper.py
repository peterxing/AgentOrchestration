import pytest

from src.common.identity import (
    IdentityGroup,
    IdentityMappingError,
    IdentityRoleMapper,
    RoleMapping,
)


def test_role_mapping_uses_external_id_after_group_rename():
    mapper = IdentityRoleMapper(
        [RoleMapping("group-admins-001", "admin", display_name="Admins")]
    )

    roles = mapper.map_roles(
        [IdentityGroup("group-admins-001", "Renamed administrators")]
    )

    assert roles == ["admin"]


def test_role_mapping_ignores_display_name_without_external_id():
    mapper = IdentityRoleMapper(
        [RoleMapping("group-admins-001", "admin", display_name="Admins")]
    )

    roles = mapper.map_roles([IdentityGroup(None, "Admins")])

    assert roles == []


def test_duplicate_display_names_do_not_grant_elevated_roles():
    mapper = IdentityRoleMapper(
        [
            RoleMapping("group-admins-001", "admin", display_name="Team"),
            RoleMapping("group-viewers-001", "viewer", display_name="Team"),
        ]
    )

    roles = mapper.map_roles(
        [
            IdentityGroup("group-viewers-001", "Team"),
            IdentityGroup(None, "Team"),
            IdentityGroup("unmapped-group", "Team"),
        ]
    )

    assert roles == ["viewer"]


def test_repair_mapping_requires_admin_approval_and_audit_metadata():
    mapper = IdentityRoleMapper(
        [RoleMapping("group-admins-001", "admin", display_name="Admins")]
    )

    with pytest.raises(IdentityMappingError, match="approval"):
        mapper.repair_mapping(
            "group-admins-001",
            "group-admins-002",
            approved_by="",
            audit_metadata={"ticket": "SEC-12"},
            reason="IdP migration",
        )

    with pytest.raises(IdentityMappingError, match="audit metadata"):
        mapper.repair_mapping(
            "group-admins-001",
            "group-admins-002",
            approved_by="admin@example.com",
            audit_metadata={},
            reason="IdP migration",
        )


def test_repair_mapping_records_admin_approval_and_switches_external_id():
    mapper = IdentityRoleMapper(
        [RoleMapping("group-admins-001", "admin", display_name="Admins")]
    )

    mapping = mapper.repair_mapping(
        "group-admins-001",
        "group-admins-002",
        approved_by="admin@example.com",
        audit_metadata={"ticket": "SEC-12", "change": "idp-migration"},
        reason="IdP migration",
    )

    old_group_roles = mapper.map_roles(
        [IdentityGroup("group-admins-001", "Admins")]
    )

    assert old_group_roles == []
    assert mapper.map_roles([IdentityGroup("group-admins-002", "Admins")]) == [
        "admin"
    ]
    assert mapping.repair_history[-1]["approved_by"] == "admin@example.com"
    assert mapping.repair_history[-1]["audit_metadata"]["ticket"] == "SEC-12"
