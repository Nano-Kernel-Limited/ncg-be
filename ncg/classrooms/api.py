from ncg.org import api as org

from .models import Classroom  # noqa: F401


def in_scope(node, grade=None, active=True):
    """
    Every classroom at or beneath an org node. This is the query audience
    expansion runs, and the reason it must not cross a service boundary: at
    district scope it returns tens of thousands of rows, at state scope
    hundreds of thousands.
    """
    qs = Classroom.objects.filter(school__in=org.schools_in(node))
    if grade is not None:
        qs = qs.filter(grade=grade)
    if active:
        qs = qs.filter(active=True)
    return qs
