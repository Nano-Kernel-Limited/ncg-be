from rest_framework import serializers

from ncg.org.models import OrgUnit, SchoolProfile


class OrgUnitSerializer(serializers.ModelSerializer):
    child_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = OrgUnit
        fields = ("id", "kind", "name", "code", "parent", "depth", "active", "child_count")
        read_only_fields = ("depth",)


class SchoolProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = SchoolProfile
        fields = (
            "latitude", "longitude", "management_type",
            "medium_of_instruction", "downlink_kbps_observed",
        )


class SchoolDetailSerializer(OrgUnitSerializer):
    profile = SchoolProfileSerializer(source="school_profile", read_only=True)
    classroom_count = serializers.IntegerField(read_only=True, required=False)
    device_count = serializers.IntegerField(read_only=True, required=False)

    class Meta(OrgUnitSerializer.Meta):
        fields = OrgUnitSerializer.Meta.fields + ("profile", "classroom_count", "device_count")
