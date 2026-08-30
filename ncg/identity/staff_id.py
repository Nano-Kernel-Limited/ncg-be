"""
Unique staff identification: a code that encodes an account's place in the
hierarchy at the moment it was created — state, district, school (whichever
apply to the role) plus a role prefix and a per-node sequence number.

Deliberately built from OrgUnit *codes*, never from another person's
identity (e.g. the district's current coordinator). A coordinator is a role
assignment that can be revoked and re-granted to someone else; a district
code is not. Encoding the district instead is exactly as informative — an
admin reading "KL-00" already knows both the state and which coordinator's
jurisdiction a teacher falls under — and never goes stale.

Generated once, at account creation, from the exact role+node being granted
(see the create-user view and the backfill command) — never regenerated
later, so it stays a stable historical record of how someone was first
onboarded even if they're later granted additional roles.
"""

from ncg.common.enums import OrgUnitKind, Role

ROLE_PREFIX = {
    Role.SUPERADMIN: "ADM",
    Role.STATE_INCHARGE: "SIN",
    Role.COORDINATOR: "CRD",
    Role.PRINCIPAL: "PRN",
    Role.SCHOOL_COORDINATOR: "SCO",
    Role.TEACHER: "TCH",
}


def hierarchy_segments(node):
    """
    The chain of OrgUnit codes above (and including) `node` that are
    meaningful for identification — never the raw numeric `path`, which
    means nothing to a human reading an ID off a list or a badge.

    Assumes `node` is of the OrgUnitKind each role is anchored to
    (`ROLE_SCOPE_KIND`) — true for every call site, since both the
    create-user view and the backfill command source `node` from a real
    RoleAssignment, which the delegation rule already constrains by kind.
    """
    if node.kind == OrgUnitKind.NATIONAL:
        return ["NAT"]
    if node.kind == OrgUnitKind.STATE:
        return [node.code]
    if node.kind == OrgUnitKind.DISTRICT:
        return [node.parent.code, node.code]
    if node.kind == OrgUnitKind.SCHOOL:
        return [node.parent.parent.code, node.parent.code, node.code]
    raise ValueError(f"unhandled OrgUnit kind: {node.kind}")


def staff_id_prefix(role, node):
    """Everything but the sequence number — shared by every holder of this
    role at this node, and what the next-sequence lookup filters on."""
    return "-".join([*hierarchy_segments(node), ROLE_PREFIX[Role(role)]])


def build_staff_id(role, node, sequence):
    return f"{staff_id_prefix(role, node)}{sequence:03d}"
