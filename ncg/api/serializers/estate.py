from rest_framework import serializers

from ncg.classrooms.models import Classroom
from ncg.devices.models import Device


class ClassroomSerializer(serializers.ModelSerializer):
    school_name = serializers.CharField(source="school.name", read_only=True)
    has_device = serializers.SerializerMethodField()

    class Meta:
        model = Classroom
        fields = (
            "id", "name", "grade", "section", "school", "school_name",
            "nominal_strength", "active", "has_device",
        )

    def get_has_device(self, obj):
        return hasattr(obj, "device")


class DeviceSerializer(serializers.ModelSerializer):
    classroom_name = serializers.CharField(source="classroom.name", read_only=True)
    school_name = serializers.CharField(source="classroom.school.name", read_only=True)

    class Meta:
        model = Device
        fields = (
            "id", "serial", "vendor", "model_name", "app_version", "status",
            "classroom", "classroom_name", "school_name", "last_seen_at", "enrolled_at",
        )
