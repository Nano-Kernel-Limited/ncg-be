from rest_framework import serializers

from ncg.access.models import RoleAssignment
from ncg.common.enums import Role
from ncg.scheduling.models import Session, SessionAudience, SessionInvitation
from ncg.staff.models import Subject


class SubjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subject
        fields = ("id", "code", "name")


class AudienceRuleSerializer(serializers.ModelSerializer):
    scope_name = serializers.CharField(source="scope_node.name", read_only=True)
    scope_kind = serializers.CharField(source="scope_node.kind", read_only=True)

    class Meta:
        model = SessionAudience
        fields = ("id", "scope_node", "scope_name", "scope_kind", "grade")


class SessionSerializer(serializers.ModelSerializer):
    teacher_name = serializers.SerializerMethodField()
    subject_name = serializers.CharField(source="subject.name", read_only=True)
    audience_rules = AudienceRuleSerializer(many=True, read_only=True)
    invitation_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = Session
        fields = (
            "id", "title", "teacher", "teacher_name", "subject", "subject_name",
            "grade", "scheduled_start", "scheduled_end", "started_at", "ended_at",
            "state", "room_name", "audience_rules", "invitation_count",
        )
        read_only_fields = ("started_at", "ended_at", "room_name")

    def get_teacher_name(self, obj):
        return f"{obj.teacher.first_name} {obj.teacher.last_name}".strip() or obj.teacher.username


class CreateSessionSerializer(serializers.ModelSerializer):
    """
    Audience is supplied as RULES, not as a list of classrooms. The rule is what
    gets stored; the expansion is derived and can be re-run.
    """

    audience = AudienceRuleSerializer(many=True, write_only=True)

    class Meta:
        model = Session
        fields = (
            "title", "teacher", "subject", "grade",
            "scheduled_start", "scheduled_end", "audience",
        )

    def validate_teacher(self, value):
        if not RoleAssignment.objects.filter(
            user=value, role=Role.TEACHER, revoked_at__isnull=True
        ).exists():
            raise serializers.ValidationError("does not hold a live TEACHER role")
        return value

    def validate(self, attrs):
        if attrs["scheduled_end"] <= attrs["scheduled_start"]:
            raise serializers.ValidationError("scheduled_end must be after scheduled_start")
        if not attrs.get("audience"):
            raise serializers.ValidationError({"audience": "at least one audience rule is required"})
        return attrs


class InvitationSerializer(serializers.ModelSerializer):
    classroom_name = serializers.CharField(source="classroom.name", read_only=True)
    school_name = serializers.CharField(source="classroom.school.name", read_only=True)

    class Meta:
        model = SessionInvitation
        fields = ("id", "classroom", "classroom_name", "school_name", "joined_at", "left_at")
