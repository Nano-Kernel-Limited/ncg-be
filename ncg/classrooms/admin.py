from django.contrib import admin

from .models import Classroom


@admin.register(Classroom)
class ClassroomAdmin(admin.ModelAdmin):
    list_display = ("name", "school", "grade", "section", "active")
    list_filter = ("grade", "active")
    raw_id_fields = ("school",)
    search_fields = ("name", "school__name", "school__code")
