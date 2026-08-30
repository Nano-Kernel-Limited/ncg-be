"""
Public surface of ncg.routing — endpoint resolution.

The single most important thing built in Phase 1. Devices must never hold a
hardcoded endpoint: the fleet is third-party supplied and maintained, and
pushing configuration to 1,500,000 devices is not a dependency anyone should
accept. A device asks at session join, every time, and gets whatever the
control plane currently says.
"""

from django.core.cache import cache

from ncg.org import api as org

from .models import EdgeRegion, RegionAssignment

NATIONAL = "national"
CACHE_TTL = 300


def region_for(node):
    """
    The region serving an org node: the nearest assignment at or above it,
    falling back to national. Cached — this is on the join path of every
    session for every classroom.
    """
    key = f"routing:region:{node.pk}"
    cached = cache.get(key)
    if cached:
        return EdgeRegion.objects.get(pk=cached)

    ancestor_ids = [int(p) for p in node.path.split("/") if p]
    assignment = (
        RegionAssignment.objects.filter(org_unit_id__in=ancestor_ids)
        .select_related("org_unit", "region")
        .order_by("-org_unit__depth")
        .first()
    )
    region = assignment.region if assignment else EdgeRegion.objects.get(code=NATIONAL)
    cache.set(key, region.pk, CACHE_TTL)
    return region


def endpoints_for(classroom):
    """
    The payload of GET /device/session/{id}/endpoints. In Phase 1 every answer
    names the national data centre; nothing about the device changes when that
    stops being true.
    """
    region = region_for(classroom.school)
    return {
        "region": region.code,
        "playback_base_url": region.playback_base_url,
        "capture_base_url": region.capture_base_url,
        "stage_base_url": region.stage_base_url,
    }


def storage_region_for(classroom):
    """Which region's object store a still from this classroom belongs in."""
    return region_for(classroom.school).kind


__all__ = ["region_for", "endpoints_for", "storage_region_for", "org"]
