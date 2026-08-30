from django.db import models


class OrgUnitKind(models.TextChoices):
    NATIONAL = "NATIONAL", "National"
    STATE = "STATE", "State"
    DISTRICT = "DISTRICT", "District"
    SCHOOL = "SCHOOL", "School"


class Role(models.TextChoices):
    """
    Ordered by authority. The delegation rule is a comparison on RANK:
    an actor may create a role strictly below their own, within their own scope.
    """

    SUPERADMIN = "SUPERADMIN", "Superadmin"
    STATE_INCHARGE = "STATE_INCHARGE", "State in-charge"
    COORDINATOR = "COORDINATOR", "Coordinator"
    PRINCIPAL = "PRINCIPAL", "Principal"
    SCHOOL_COORDINATOR = "SCHOOL_COORDINATOR", "School coordinator"
    TEACHER = "TEACHER", "Teacher"


ROLE_RANK = {
    Role.SUPERADMIN: 0,
    Role.STATE_INCHARGE: 1,
    Role.COORDINATOR: 2,
    Role.PRINCIPAL: 3,
    Role.SCHOOL_COORDINATOR: 3,
    Role.TEACHER: 4,
}

# The scope kind each role is anchored at. A role assignment whose node is of a
# different kind is rejected at write time.
ROLE_SCOPE_KIND = {
    Role.SUPERADMIN: OrgUnitKind.NATIONAL,
    Role.STATE_INCHARGE: OrgUnitKind.STATE,
    Role.COORDINATOR: OrgUnitKind.DISTRICT,
    Role.PRINCIPAL: OrgUnitKind.SCHOOL,
    Role.SCHOOL_COORDINATOR: OrgUnitKind.SCHOOL,
    Role.TEACHER: OrgUnitKind.SCHOOL,
}


class CapturePhase(models.TextChoices):
    START = "START", "Session start"
    END = "END", "Session end"


class AttendanceMethod(models.TextChoices):
    DETECTED = "DETECTED", "Detected"
    CORRECTED = "CORRECTED", "Corrected by teacher"
    MANUAL = "MANUAL", "Entered manually"
    ABSENT = "ABSENT", "No capture"


class SessionState(models.TextChoices):
    SCHEDULED = "SCHEDULED", "Scheduled"
    LIVE = "LIVE", "Live"
    ENDED = "ENDED", "Ended"
    CANCELLED = "CANCELLED", "Cancelled"


class StorageRegion(models.TextChoices):
    """
    Phase 1 writes NATIONAL to every row. The column exists now so that Phase 2
    is a migration of bytes and not of schema.
    """

    NATIONAL = "national", "National data centre"
    STATE = "state", "State data centre"
