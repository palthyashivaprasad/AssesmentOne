"""Role-Based Access Control (RBAC) policy enforcement for users and agent tools."""

from .schemas import Role


# Permissions required for high-impact platform & agent actions
ACTION_PERMISSIONS: dict[str, set[Role]] = {
    "case:create": {Role.OPERATIONS, Role.PRODUCT_MANAGER, Role.ENGINEER, Role.ADMIN},
    "case:message": {Role.OPERATIONS, Role.PRODUCT_MANAGER, Role.ENGINEER, Role.ADMIN},
    "tool:read_logs": {Role.OPERATIONS, Role.PRODUCT_MANAGER, Role.ENGINEER, Role.ADMIN},
    "tool:query_ops_db": {Role.OPERATIONS, Role.PRODUCT_MANAGER, Role.ENGINEER, Role.ADMIN},
    "tool:read_code": {Role.OPERATIONS, Role.PRODUCT_MANAGER, Role.ENGINEER, Role.ADMIN},
    "tool:reproduce_bug": {Role.OPERATIONS, Role.PRODUCT_MANAGER, Role.ENGINEER, Role.ADMIN},
    "tool:sandbox_patch_and_test": {
        # Agent may stage sandbox fixes on behalf of triage/eng, never production
        Role.OPERATIONS,
        Role.PRODUCT_MANAGER,
        Role.ENGINEER,
        Role.ADMIN,
    },
    "approval:pr_merge": {Role.ENGINEER, Role.ADMIN},
    "approval:prd_signoff": {Role.PRODUCT_MANAGER, Role.ADMIN},
    "approval:conflict_resolve": {Role.PRODUCT_MANAGER, Role.ADMIN},
    "approval:escalation_ack": {Role.ENGINEER, Role.ADMIN},
    "knowledge:ingest": {Role.PRODUCT_MANAGER, Role.ENGINEER, Role.ADMIN},
    "case:validate_closure": {Role.OPERATIONS, Role.PRODUCT_MANAGER, Role.ENGINEER, Role.ADMIN},
    "prod:direct_deploy": set(),  # Strictly forbidden for all autonomous paths
}


def is_authorized(role: Role, action: str) -> bool:
    allowed = ACTION_PERMISSIONS.get(action, set())
    return role in allowed


def require_authorized(role: Role, action: str) -> None:
    if not is_authorized(role, action):
        allowed_roles = sorted(r.value for r in ACTION_PERMISSIONS.get(action, set()))
        raise PermissionError(
            f"RBAC denied: role '{role.value}' cannot perform '{action}'. "
            f"Allowed roles: {allowed_roles or ['NONE (forbidden)']}"
        )
