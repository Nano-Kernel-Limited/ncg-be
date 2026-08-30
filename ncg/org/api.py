"""
Public surface of ncg.org.

Other modules ask questions about the tree here. They do not traverse it — no
`classroom.school.parent.parent`, because at 1.5M nodes that is where the
queries go to die and because it puts tree knowledge in modules that should not
have it.
"""

from ncg.common.enums import OrgUnitKind

from .models import OrgUnit, SchoolProfile  # noqa: F401


def get(node_id):
    return OrgUnit.objects.get(pk=node_id)


def subtree(node):
    """Every node at or beneath `node`, as a queryset. One index prefix scan."""
    return OrgUnit.objects.filter(path__startswith=node.path)


def subtree_ids(node):
    return subtree(node).values_list("id", flat=True)


def schools_in(node):
    return subtree(node).filter(kind=OrgUnitKind.SCHOOL, active=True)


def is_within(node, ancestor):
    """
    True when `node` is at or beneath `ancestor`. This is the whole of scope
    checking, and it is a string prefix test rather than a query.
    """
    return node.path.startswith(ancestor.path)


def ancestors(node):
    ids = [int(p) for p in node.path.split("/") if p]
    return OrgUnit.objects.filter(pk__in=ids).order_by("depth")


def denormalised_keys(node):
    """
    The hierarchy columns written onto every fact row so ClickHouse never joins
    on read: state_id, district_id, school_id.
    """
    return {
        "state_id": node.state_id,
        "district_id": node.district_id,
        "school_id": node.pk if node.kind == OrgUnitKind.SCHOOL else None,
    }
