from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from ncg.access.models import RoleAssignment
from ncg.common.enums import Role
from ncg.identity.models import AppUser


class RoleAssignmentSerializer(serializers.ModelSerializer):
    scope_name = serializers.CharField(source="scope_node.name", read_only=True)
    scope_kind = serializers.CharField(source="scope_node.kind", read_only=True)

    class Meta:
        model = RoleAssignment
        fields = ("id", "role", "scope_node", "scope_name", "scope_kind", "created_at")


class UserSerializer(serializers.ModelSerializer):
    roles = RoleAssignmentSerializer(source="role_assignments", many=True, read_only=True)
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = AppUser
        fields = (
            "id", "username", "staff_id", "first_name", "last_name", "full_name",
            "phone", "is_active", "locked_until", "roles",
        )

    def get_full_name(self, obj):
        return f"{obj.first_name} {obj.last_name}".strip() or obj.username


class CreateUserSerializer(serializers.Serializer):
    """
    Creating a user and granting their first role is one operation. A user with
    no role assignment has no scope and can do nothing, so the two are never
    allowed to come apart.
    """

    username = serializers.CharField(max_length=150)
    first_name = serializers.CharField(max_length=150, allow_blank=True, default="")
    last_name = serializers.CharField(max_length=150, allow_blank=True, default="")
    phone = serializers.CharField(max_length=16, allow_blank=True, default="")
    password = serializers.CharField(write_only=True)
    role = serializers.ChoiceField(choices=Role.choices)
    scope_node = serializers.IntegerField()

    def validate_username(self, value):
        if AppUser.objects.filter(username=value).exists():
            raise serializers.ValidationError("username already taken")
        return value

    def validate_password(self, value):
        validate_password(value)
        return value
