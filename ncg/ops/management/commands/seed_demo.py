"""
Demo data.

Builds a plausible slice of the grid: an org tree with real district names,
schools with classrooms and enrolled devices, staff at every role, sessions in
all three states, and captures with headcounts — including the awkward cases
that make the review queue worth having.

    make seed-demo                 ~12 schools     seconds
    make seed-demo SCALE=medium    ~160 schools    under a minute
    make seed-demo SCALE=large     ~4,000 schools  a few minutes

Deterministic: the same --seed produces the same data, so a bug found against
demo data can be reproduced by whoever you hand it to.
"""

import random
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from ncg.access import api as access
from ncg.access.models import RoleAssignment
from ncg.audit import api as audit
from ncg.audit.models import AuditLog
from ncg.capture import storage
from ncg.capture.models import CaptureEvent, CaptureFrame
from ncg.classrooms.models import Classroom
from ncg.common.enums import (
    AttendanceMethod,
    CapturePhase,
    OrgUnitKind,
    Role,
    SessionState,
    StorageRegion,
)
from ncg.devices.models import Device
from ncg.identity.models import AppUser, DeviceCredential
from ncg.org.models import OrgUnit, SchoolProfile
from ncg.outbox import api as outbox
from ncg.outbox.models import OutboxRecord
from ncg.routing.models import EdgeRegion
from ncg.scheduling import api as scheduling
from ncg.scheduling.models import Session, SessionAudience
from ncg.staff.models import Subject, TeacherProfile

DEMO_PASSWORD = "demo1234"

# A 1x1 JPEG. Placeholder bytes only — the demo data contains no imagery, and
# there is nothing in this repository that a detection model could be run over.
PLACEHOLDER_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb0043001b12141714111b1716171e"
    "1c1b2028422b28252528513a3d3042605565645f555d5b6a7899816a7190735b5d85b586"
    "909ea3abadab6780bcc9baa6c799a8aba4ffdb0043011c1e1e2823284e2b2b4ea46e5d6e"
    "a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4a4"
    "a4a4a4a4a4a4a4a4a4a4a4a4a4a4ffc00011080001000103012200021101031101ffc400"
    "1f0000010501010101010100000000000000000102030405060708090a0bffc400b51000"
    "02010303020403050504040000017d010203000411051221314106135161072271143281"
    "91a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a"
    "434445464748494a535455565758595a636465666768696a737475767778797a83848586"
    "8788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6"
    "c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffc400"
    "1f0100030101010101010101010000000000000102030405060708090a0bffc400b51100"
    "020102040403040705040400010277000102031104052131061241510761711322328108"
    "144291a1b1c109233352f0156272d10a162434e125f11718191a262728292a3536373839"
    "3a434445464748494a535455565758595a636465666768696a737475767778797a828384"
    "85868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4"
    "c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9eaf2f3f4f5f6f7f8f9faffda00"
    "0c03010002110311003f0028a28a00ffd9"
)

SCALES = {
    "single": dict(states=1, districts=1, schools=1, sections=2, teachers=1, sessions=1),
    "small": dict(states=2, districts=2, schools=3, sections=2, teachers=3, sessions=6),
    "medium": dict(states=4, districts=4, schools=10, sections=2, teachers=3, sessions=20),
    "large": dict(states=8, districts=10, schools=50, sections=3, teachers=2, sessions=40),
}

STATES = [
    ("Kerala", "KL", ["Ernakulam", "Thrissur", "Kozhikode", "Palakkad", "Kollam",
                      "Alappuzha", "Kannur", "Wayanad", "Idukki", "Kottayam"]),
    ("Rajasthan", "RJ", ["Jaipur", "Jodhpur", "Udaipur", "Kota", "Ajmer",
                         "Bikaner", "Alwar", "Bharatpur", "Sikar", "Pali"]),
    ("Assam", "AS", ["Kamrup", "Dibrugarh", "Jorhat", "Cachar", "Nagaon",
                     "Sonitpur", "Barpeta", "Dhubri", "Tinsukia", "Golaghat"]),
    ("Odisha", "OD", ["Khordha", "Cuttack", "Ganjam", "Sundargarh", "Balasore",
                      "Mayurbhanj", "Puri", "Sambalpur", "Koraput", "Bolangir"]),
    ("Punjab", "PB", ["Ludhiana", "Amritsar", "Jalandhar", "Patiala", "Bathinda",
                      "Mohali", "Hoshiarpur", "Ferozepur", "Sangrur", "Moga"]),
    ("Gujarat", "GJ", ["Ahmedabad", "Surat", "Vadodara", "Rajkot", "Bhavnagar",
                       "Jamnagar", "Junagadh", "Kutch", "Anand", "Mehsana"]),
    ("Jharkhand", "JH", ["Ranchi", "Dhanbad", "Bokaro", "Hazaribagh", "Deoghar",
                         "Giridih", "Palamu", "Dumka", "Ramgarh", "Chatra"]),
    ("Meghalaya", "ML", ["East Khasi Hills", "West Garo Hills", "Ri Bhoi", "Jaintia Hills",
                         "South Garo Hills", "West Khasi Hills", "East Garo Hills",
                         "North Garo Hills", "South West Khasi Hills", "Eastern West Khasi Hills"]),
]

SCHOOL_PREFIXES = ["GHSS", "GHS", "GUPS", "GLPS", "Govt. Model School"]
SCHOOL_SUFFIXES = ["North", "South", "East", "West", "Central", "Town", "Rural",
                   "New Colony", "Market Road", "Riverside"]

SUBJECTS = [
    ("MATH", "Mathematics"), ("SCI", "Science"), ("ENG", "English"),
    ("HIN", "Hindi"), ("SOC", "Social Studies"), ("COMP", "Computer Science"),
]

LESSONS = {
    "MATH": ["Fractions", "Linear equations", "Mensuration", "Ratio and proportion"],
    "SCI": ["Photosynthesis", "States of matter", "Electric circuits", "The human eye"],
    "ENG": ["Reading comprehension", "Tenses", "Letter writing", "Poetry appreciation"],
    "HIN": ["Kahani lekhan", "Vyakaran", "Kavita", "Patra lekhan"],
    "SOC": ["The Mughal empire", "Monsoon and climate", "The Constitution", "Rivers of India"],
    "COMP": ["Spreadsheets", "Introduction to algorithms", "Internet safety", "Typing skills"],
}

VENDORS = ["Bharat Displays", "Sundaram Tech", "Kavach Systems", "Netra Devices"]


class Command(BaseCommand):
    help = "Seed demo data. Never run against production."

    def add_arguments(self, parser):
        parser.add_argument("--scale", choices=sorted(SCALES), default="small")
        parser.add_argument("--seed", type=int, default=20260818)
        parser.add_argument("--reset", action="store_true", help="Delete existing demo data first")
        parser.add_argument(
            "--audit-all",
            action="store_true",
            help="Route every role grant through access.grant. Correct but slow: the "
                 "audit chain serialises writers by design.",
        )
        parser.add_argument("--force", action="store_true", help="Allow running in prod")

    def handle(self, *args, **opts):
        if settings.ENVIRONMENT == "prod" and not opts["force"]:
            raise CommandError("refusing to seed demo data in prod (use --force if you mean it)")

        self.rng = random.Random(opts["seed"])
        self.scale = opts["scale"]
        self.cfg = SCALES[opts["scale"]]
        self.audit_all = opts["audit_all"]
        self.password_hash = make_password(DEMO_PASSWORD)
        started = timezone.now()

        if opts["reset"]:
            self.reset()

        self.region = self.ensure_region()
        self.root = self.ensure_root()
        self.subjects = self.ensure_subjects()

        self.superadmin = self.create_superadmin()
        tree = self.build_tree()
        self.tree = tree
        self.build_classrooms_and_devices(tree)
        self.build_staff(tree)
        self.build_sessions(tree)

        elapsed = (timezone.now() - started).total_seconds()
        self.report(elapsed)

    # ------------------------------------------------------------------ setup

    def reset(self):
        self.stdout.write("resetting…")
        # A queryset delete bypasses AuditLog.delete(), which is exactly why that
        # model-level guard exists: it stops application code from removing an
        # entry, not a DBA or a demo reset. Nothing else in the codebase does this.
        if storage.backend() == "filesystem":
            storage.reset(StorageRegion.NATIONAL)
        AuditLog.objects.all().delete()
        OutboxRecord.objects.all().delete()
        CaptureFrame.objects.all().delete()
        CaptureEvent.objects.all().delete()
        SessionAudience.objects.all().delete()
        Session.objects.all().delete()
        TeacherProfile.objects.all().delete()
        RoleAssignment.objects.all().delete()
        Device.objects.all().delete()
        DeviceCredential.objects.all().delete()
        Classroom.objects.all().delete()
        SchoolProfile.objects.all().delete()
        AppUser.objects.filter(is_superuser=False).delete()
        # Depth-first: children hold PROTECTed references to their parents.
        for depth in range(3, -1, -1):
            OrgUnit.objects.filter(depth=depth).delete()

    def ensure_region(self):
        region, _ = EdgeRegion.objects.get_or_create(
            code="national",
            defaults=dict(
                name="National data centre",
                kind=StorageRegion.NATIONAL,
                playback_base_url="https://cdn.ncg.localhost",
                capture_base_url="https://capture.ncg.localhost",
                stage_base_url="wss://stage.ncg.localhost",
            ),
        )
        return region

    def ensure_root(self):
        root, _ = OrgUnit.objects.get_or_create(
            code="IN", defaults=dict(kind=OrgUnitKind.NATIONAL, name="India")
        )
        return root

    def ensure_subjects(self):
        return {
            code: Subject.objects.get_or_create(code=code, defaults={"name": name})[0]
            for code, name in SUBJECTS
        }

    def create_superadmin(self):
        # update_or_create, not get_or_create: a --reset run keeps this one
        # account alive across resets on purpose (it's the one login nothing
        # else depends on discovering), which means a get_or_create here would
        # silently leave a stale password behind on every run after the first.
        user, _ = AppUser.objects.update_or_create(
            username="superadmin",
            defaults=dict(
                first_name="Grid", last_name="Administrator",
                password=self.password_hash, must_change_password=False,
                is_staff=True, is_superuser=True, failed_logins=0, locked_until=None,
            ),
        )
        RoleAssignment.objects.get_or_create(
            user=user, role=Role.SUPERADMIN, scope_node=self.root, revoked_at=None
        )
        return user

    # ------------------------------------------------------------------- tree

    def build_tree(self):
        """States and districts one at a time (few rows); schools in bulk."""
        cfg = self.cfg
        tree = []
        self.stdout.write("building the org tree…")

        for s in range(cfg["states"]):
            state_name, state_code, district_names = STATES[s]
            state = OrgUnit.objects.create(
                kind=OrgUnitKind.STATE, name=state_name, code=state_code, parent=self.root
            )
            districts = []
            for d in range(cfg["districts"]):
                district = OrgUnit.objects.create(
                    kind=OrgUnitKind.DISTRICT,
                    name=district_names[d],
                    code=f"{state_code}-{d:02d}",
                    parent=state,
                )
                districts.append((district, self.bulk_schools(district, state_code, d)))
            tree.append((state, districts))

        total = sum(len(schools) for _, ds in tree for _, schools in ds)
        self.stdout.write(f"  {len(tree)} states, "
                          f"{sum(len(ds) for _, ds in tree)} districts, {total} schools")
        return tree

    def bulk_schools(self, district, state_code, d_index):
        """
        bulk_create skips OrgUnit.save(), so the materialised path is computed
        here and written back in one update. The tree is the hot read path; it
        is worth being deliberate about how it gets built.
        """
        pending = []
        for i in range(self.cfg["schools"]):
            prefix = self.rng.choice(SCHOOL_PREFIXES)
            suffix = self.rng.choice(SCHOOL_SUFFIXES)
            pending.append(
                OrgUnit(
                    kind=OrgUnitKind.SCHOOL,
                    name=f"{prefix} {district.name} {suffix}",
                    code=f"{state_code}{d_index:02d}{i:05d}",
                    parent=district,
                    depth=district.depth + 1,
                    path="",
                )
            )
        schools = OrgUnit.objects.bulk_create(pending)
        for school in schools:
            school.path = f"{district.path}{school.pk}/"
        OrgUnit.objects.bulk_update(schools, ["path"], batch_size=1000)

        SchoolProfile.objects.bulk_create(
            [
                SchoolProfile(
                    org_unit=school,
                    latitude=round(self.rng.uniform(8.0, 34.0), 6),
                    longitude=round(self.rng.uniform(68.0, 96.0), 6),
                    management_type=self.rng.choice(["Department of Education", "Local body"]),
                    medium_of_instruction=self.rng.choice(["English", "Hindi", "Regional"]),
                    # The 1 Mbps floor is a design constant, not a guarantee.
                    # Some schools sit under it, which is the interesting case.
                    downlink_kbps_observed=self.rng.choice(
                        [640, 780, 900, 1000, 1200, 1500, 2000, 2000, 4000]
                    ),
                )
                for school in schools
            ],
            batch_size=1000,
        )
        return schools

    # ----------------------------------------------------- classrooms, devices

    def build_classrooms_and_devices(self, tree):
        self.stdout.write("building classrooms and enrolling devices…")
        sections = ["A", "B", "C"][: self.cfg["sections"]]
        classrooms = []
        for _, districts in tree:
            for _, schools in districts:
                batch = []
                for school in schools:
                    for grade in (6, 7, 8):
                        for section in sections:
                            batch.append(
                                Classroom(
                                    school=school,
                                    name=f"{grade}-{section}",
                                    grade=grade,
                                    section=section,
                                    # Indicative only. There is no enrolment
                                    # baseline, so this is never a denominator.
                                    nominal_strength=self.rng.randint(28, 52),
                                )
                            )
                classrooms.extend(Classroom.objects.bulk_create(batch, batch_size=2000))

        now = timezone.now()
        credentials = DeviceCredential.objects.bulk_create(
            [
                DeviceCredential(
                    fingerprint=f"{self.rng.getrandbits(256):064x}",
                    expires_at=now + timedelta(days=730),
                )
                for _ in classrooms
            ],
            batch_size=2000,
        )
        Device.objects.bulk_create(
            [
                Device(
                    classroom=classroom,
                    credential=credential,
                    serial=f"NCG-{classroom.pk:08d}",
                    vendor=self.rng.choice(VENDORS),
                    model_name=self.rng.choice(["CR-100", "CR-200", "EduBox 3"]),
                    app_version=self.rng.choice(["1.4.2", "1.4.2", "1.5.0", "1.3.9"]),
                    status=self.rng.choices(
                        [Device.Status.ENROLLED, Device.Status.SUSPENDED], [0.97, 0.03]
                    )[0],
                    last_seen_at=now - timedelta(minutes=self.rng.randint(1, 4000)),
                )
                for classroom, credential in zip(classrooms, credentials)
            ],
            batch_size=2000,
        )
        self.classrooms = classrooms
        self.stdout.write(f"  {len(classrooms)} classrooms, {len(credentials)} devices")

    # ------------------------------------------------------------------ staff

    def build_staff(self, tree):
        """
        The top of the tree goes through access.grant, so the delegation rule is
        genuinely exercised and the audit chain has real entries in it. School
        level is bulk-inserted unless --audit-all: the chain serialises writers
        by design, and at scale that is thousands of serialised transactions.
        """
        self.stdout.write("creating staff…")
        self.teachers_by_district = {}
        bulk_users, bulk_roles, bulk_profiles = [], [], []
        counts = dict(state_incharge=0, coordinator=0, principal=0, school_coord=0, teacher=0)

        for state, districts in tree:
            si = self.user(f"si_{state.code.lower()}", "State", f"In-charge {state.name}")
            access.grant(self.superadmin, si, Role.STATE_INCHARGE, state)
            counts["state_incharge"] += 1

            for district, schools in districts:
                coord = self.user(f"coord_{district.code.lower().replace('-', '_')}",
                                  "District", f"Coordinator {district.name}")
                access.grant(si, coord, Role.COORDINATOR, district)
                counts["coordinator"] += 1

                district_teachers = []
                for school in schools:
                    principal = self.pending_user(
                        bulk_users, f"principal_{school.code.lower()}", "Principal", school.name
                    )
                    sc = self.pending_user(
                        bulk_users, f"sc_{school.code.lower()}", "School", f"Coordinator {school.name}"
                    )
                    bulk_roles.append((principal, Role.PRINCIPAL, school))
                    bulk_roles.append((sc, Role.SCHOOL_COORDINATOR, school))
                    counts["principal"] += 1
                    counts["school_coord"] += 1

                    for t in range(self.cfg["teachers"]):
                        teacher = self.pending_user(
                            bulk_users, f"teacher_{school.code.lower()}_{t}", "Teacher",
                            f"{t + 1} {school.name}"
                        )
                        bulk_roles.append((teacher, Role.TEACHER, school))
                        subject_codes = self.rng.sample([c for c, _ in SUBJECTS], k=2)
                        bulk_profiles.append((teacher, subject_codes))
                        district_teachers.append((teacher, subject_codes))
                        counts["teacher"] += 1

                self.teachers_by_district[district.pk] = district_teachers

        AppUser.objects.bulk_create(bulk_users, batch_size=2000)

        if self.audit_all:
            for user, role, node in bulk_roles:
                RoleAssignment.objects.create(
                    user=user, role=role, scope_node=node, granted_by=self.superadmin
                )
                audit.record(
                    action=audit.ROLE_GRANTED, target_type="app_user", target_id=user.pk,
                    actor=self.superadmin, scope_node_id=node.pk, role=role,
                )
        else:
            RoleAssignment.objects.bulk_create(
                [
                    RoleAssignment(user=user, role=role, scope_node=node,
                                   granted_by=self.superadmin)
                    for user, role, node in bulk_roles
                ],
                batch_size=2000,
            )

        profiles = TeacherProfile.objects.bulk_create(
            [
                TeacherProfile(
                    user=teacher,
                    grades=self.rng.sample([6, 7, 8], k=2),
                    languages=self.rng.sample(["en", "hi", "ml", "or", "pa"], k=2),
                    employee_code=f"EMP{teacher.pk:07d}",
                )
                for teacher, _ in bulk_profiles
            ],
            batch_size=2000,
        )
        through = TeacherProfile.subjects.through
        through.objects.bulk_create(
            [
                through(teacherprofile_id=profile.pk, subject_id=self.subjects[code].pk)
                for profile, (_, codes) in zip(profiles, bulk_profiles)
                for code in codes
            ],
            batch_size=2000,
        )

        self.staff_counts = counts
        self.stdout.write(
            "  " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items())
        )
        if not self.audit_all:
            self.stdout.write(self.style.WARNING(
                "  school-level grants were bulk-inserted and are NOT in the audit log "
                "(use --audit-all for a fully audited tree)"
            ))

    def user(self, username, first, last):
        return AppUser.objects.create(
            username=username, first_name=first, last_name=last,
            password=self.password_hash, must_change_password=False,
        )

    def pending_user(self, bucket, username, first, last):
        user = AppUser(
            username=username, first_name=first, last_name=last,
            password=self.password_hash, must_change_password=False,
        )
        bucket.append(user)
        return user

    # --------------------------------------------------------------- sessions

    def build_sessions(self, tree):
        """
        Sessions in all three states, because each exercises a different path:
        ENDED produces captures and outbox rows, LIVE exercises playback and the
        stage, SCHEDULED exercises expansion against a tree that may still change.
        """
        self.stdout.write("scheduling sessions and capturing attendance…")
        now = timezone.now()
        districts = [(d, s) for _, ds in tree for d, s in ds]
        total_sessions = self.cfg["sessions"]

        self.session_stats = dict(ended=0, live=0, scheduled=0, invitations=0, frames=0)

        if self.scale == "single":
            self.build_single_session(districts)
            self.stdout.write(
                "  {scheduled} scheduled · {invitations} invitations".format(**self.session_stats)
            )
            return

        for i in range(total_sessions):
            district, _ = districts[i % len(districts)]
            teachers = self.teachers_by_district[district.pk]
            if not teachers:
                continue
            teacher, subject_codes = self.rng.choice(teachers)
            code = self.rng.choice(subject_codes)
            grade = self.rng.choice([6, 7, 8])

            if i < total_sessions * 0.6:
                state = SessionState.ENDED
                # Spread wider than CAPTURE_RETENTION_DAYS on purpose, so the
                # data set contains frames whose images have already been purged
                # and whose headcounts survived. That asymmetry is the design.
                start = now - timedelta(
                    days=self.rng.randint(1, int(settings.CAPTURE_RETENTION_DAYS * 1.6)),
                    hours=self.rng.randint(0, 5),
                )
            elif i < total_sessions * 0.7:
                state = SessionState.LIVE
                start = now - timedelta(minutes=self.rng.randint(5, 30))
            else:
                state = SessionState.SCHEDULED
                start = now + timedelta(days=self.rng.randint(1, 10))

            with transaction.atomic():
                session = Session.objects.create(
                    teacher=teacher,
                    subject=self.subjects[code],
                    grade=grade,
                    title=self.rng.choice(LESSONS[code]),
                    scheduled_start=start,
                    scheduled_end=start + timedelta(minutes=45),
                    started_at=start if state != SessionState.SCHEDULED else None,
                    ended_at=start + timedelta(minutes=45) if state == SessionState.ENDED else None,
                    state=state,
                    room_name=f"rm-{i:04d}",
                )
                SessionAudience.objects.create(session=session, scope_node=district, grade=grade)
                invited = scheduling.expand_audience(session)
                self.session_stats["invitations"] += invited
                self.session_stats[state.lower()] += 1

                if state == SessionState.ENDED:
                    self.session_stats["frames"] += self.capture_for(session, teacher, start)

        self.stdout.write(
            "  {ended} ended, {live} live, {scheduled} scheduled · "
            "{invitations} invitations · {frames} frames".format(**self.session_stats)
        )

    def build_single_session(self, districts):
        """
        The `single` scale's one deliberate session: SCHEDULED rather than
        drawn from the usual ended/live/scheduled mix, so a walkthrough starts
        by actually pressing "Go live" instead of finding it already running.
        Audience is the school itself, not the district — with one school per
        district here it reaches the same classrooms either way, but naming
        the school directly is the honest version of what this demo is.
        """
        district, schools = districts[0]
        school = schools[0]
        teacher, subject_codes = self.teachers_by_district[district.pk][0]
        code = subject_codes[0]
        grade = 6
        now = timezone.now()

        session = Session.objects.create(
            teacher=teacher,
            subject=self.subjects[code],
            grade=grade,
            title=LESSONS[code][0],
            scheduled_start=now,
            scheduled_end=now + timedelta(minutes=45),
            state=SessionState.SCHEDULED,
            room_name="",
        )
        SessionAudience.objects.create(session=session, scope_node=school, grade=grade)
        self.session_stats["invitations"] = scheduling.expand_audience(session)
        self.session_stats["scheduled"] = 1
        self.demo_session = session

    def capture_for(self, session, teacher, start):
        """
        Two captures per session, and deliberately imperfect ones: a handful of
        classrooms never upload, some frames come back with low confidence, and
        a few have already passed their retention window and been purged.
        """
        classroom_ids = list(session.invitations.values_list("classroom_id", flat=True))
        if not classroom_ids:
            return 0

        retention = timedelta(days=settings.CAPTURE_RETENTION_DAYS)
        frames = 0

        for phase, offset in ((CapturePhase.START, 2), (CapturePhase.END, 43)):
            triggered = start + timedelta(minutes=offset)
            event = CaptureEvent.objects.create(
                session=session,
                phase=phase,
                triggered_by_id=teacher.pk,
                expected_frames=len(classroom_ids),
            )
            CaptureEvent.objects.filter(pk=event.pk).update(triggered_at=triggered)

            batch = []
            for classroom_id in classroom_ids:
                # A capture success rate below 100% is the normal case, and the
                # §13 supply-contract metric depends on it being visible.
                if self.rng.random() < 0.04:
                    continue

                base = self.rng.randint(24, 46)
                if phase == CapturePhase.END:
                    base = max(8, base - self.rng.randint(0, 6))
                confidence = round(self.rng.betavariate(9, 2), 3)
                purge_after = triggered + retention
                expired = purge_after < timezone.now()
                # Most expired frames have been swept; a minority are left due,
                # so `make purge-frames` has real work to do and the backlog is
                # visible rather than assumed to be zero.
                purged = expired and self.rng.random() < 0.7

                review = CaptureFrame.Review.PENDING
                method = AttendanceMethod.DETECTED
                if confidence >= 0.85:
                    review = CaptureFrame.Review.CONFIRMED
                elif self.rng.random() < 0.3:
                    review, method = CaptureFrame.Review.CORRECTED, AttendanceMethod.CORRECTED

                batch.append(
                    CaptureFrame(
                        capture_event=event,
                        classroom_id=classroom_id,
                        object_key=None if purged else f"stills/{session.pk}/{classroom_id}-{phase}.jpg",
                        storage_region=StorageRegion.NATIONAL,
                        purge_after=purge_after,
                        purged_at=purge_after if purged else None,
                        headcount=base,
                        confidence=confidence,
                        model_version="headcount-v0",
                        method=method,
                        review_state=review,
                        reviewed_by_id=teacher.pk if review != CaptureFrame.Review.PENDING else None,
                        reviewed_at=triggered + timedelta(hours=1)
                        if review != CaptureFrame.Review.PENDING else None,
                        correction_reason="Two pupils outside frame"
                        if method == AttendanceMethod.CORRECTED else "",
                        uploaded_at=triggered + timedelta(seconds=self.rng.randint(2, 40)),
                        latency_ms=self.rng.randint(300, 9000),
                    )
                )

            created = CaptureFrame.objects.bulk_create(batch, batch_size=2000)
            CaptureEvent.objects.filter(pk=event.pk).update(received_frames=len(created))
            frames += len(created)
            self.write_placeholder_objects(created)

        # Path B: the fact and its outbox row in one transaction. This is inside
        # the caller's atomic block.
        outbox.enqueue(
            outbox.SESSION_COMPLETED,
            dedup_key=session.pk,
            payload={"session_id": session.pk, "classrooms": len(classroom_ids)},
            version=session.version,
        )
        return frames

    def write_placeholder_objects(self, frames):
        """
        Put actual bytes behind every unpurged frame, so `make purge-frames`
        deletes something real and the retention sweep can be watched rather
        than taken on trust. Only the filesystem backend; against MinIO the
        seeder leaves the store alone.
        """
        if storage.backend() != "filesystem":
            return
        for frame in frames:
            if frame.object_key:
                storage.put_object(frame.storage_region, frame.object_key, PLACEHOLDER_JPEG)

    # ----------------------------------------------------------------- report

    def report(self, elapsed):
        pending = CaptureFrame.objects.filter(
            review_state=CaptureFrame.Review.PENDING
        ).count()
        purged = CaptureFrame.objects.filter(purged_at__isnull=False).count()
        due = CaptureFrame.objects.filter(
            purge_after__lte=timezone.now(), purged_at__isnull=True, object_key__isnull=False
        ).count()

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(f"seeded in {elapsed:.1f}s"))
        self.stdout.write("")
        self.stdout.write(f"  org units      {OrgUnit.objects.count():>8}")
        self.stdout.write(f"  classrooms     {Classroom.objects.count():>8}")
        self.stdout.write(f"  devices        {Device.objects.count():>8}")
        self.stdout.write(f"  users          {AppUser.objects.count():>8}")
        self.stdout.write(f"  role grants    {RoleAssignment.objects.count():>8}")
        self.stdout.write(f"  sessions       {Session.objects.count():>8}")
        self.stdout.write(f"  invitations    {self.session_stats['invitations']:>8}")
        self.stdout.write(f"  capture frames {CaptureFrame.objects.count():>8}")
        self.stdout.write(f"    awaiting review {pending:>6}")
        self.stdout.write(f"    already purged  {purged:>6}")
        self.stdout.write(f"    due for purge   {due:>6}   (try: make purge-frames)")
        if storage.backend() == "filesystem":
            held = storage.usage_bytes(StorageRegion.NATIONAL)
            self.stdout.write(f"  stills on disk {held / 1024:>7.0f} KiB  "
                              f"({storage._root(StorageRegion.NATIONAL)})")
        self.stdout.write(f"  audit entries  {AuditLog.objects.count():>8}")
        self.stdout.write(f"  outbox pending {OutboxRecord.objects.filter(status=OutboxRecord.Status.PENDING).count():>8}")
        self.stdout.write("")
        self.stdout.write(f"  every account password: {DEMO_PASSWORD}")
        if self.scale == "single":
            state, districts = self.tree[0]
            district, schools = districts[0]
            school = schools[0]
            self.stdout.write(f"  school: {school.name}")
            self.stdout.write(f"  state in-charge       si_{state.code.lower()}")
            self.stdout.write(f"  district coordinator  coord_{district.code.lower().replace('-', '_')}")
            self.stdout.write(f"  principal             principal_{school.code.lower()}")
            self.stdout.write(f"  school coordinator    sc_{school.code.lower()}")
            self.stdout.write(f"  teacher               teacher_{school.code.lower()}_0")
            self.stdout.write(f"  demo session          #{self.demo_session.pk} "
                              f"\"{self.demo_session.title}\" · grade {self.demo_session.grade} · SCHEDULED")
        else:
            self.stdout.write("  try:  superadmin · si_kl · coord_kl_00 · principal_<school code>")
