from django.contrib import admin
from django.utils.html import format_html
from .models import PipelineRun, DataFreshness, ErrorLog


@admin.register(PipelineRun)
class PipelineRunAdmin(admin.ModelAdmin):
    list_display = ("pipeline", "status_badge", "started_at", "finished_at", "rows_processed", "rows_rejected")
    list_filter = ("pipeline", "status")
    search_fields = ("source_file", "notes")

    def status_badge(self, obj):
        colors = {"SUCCESS": "#1a7f37", "FAILURE": "#c62828", "RUNNING": "#e08b00"}
        color = colors.get(obj.status, "#666")
        return format_html('<b style="color: {};">{}</b>', color, obj.status)
    status_badge.short_description = "Status"


@admin.register(DataFreshness)
class DataFreshnessAdmin(admin.ModelAdmin):
    list_display = ("pipeline", "last_success_at", "last_row_count", "freshness_status")

    def freshness_status(self, obj):
        if obj.is_stale:
            return format_html('<b style="color: #c62828;">{}</b>', "STALE")
        return format_html('<b style="color: #1a7f37;">{}</b>', "FRESH")
    freshness_status.short_description = "Freshness"


@admin.register(ErrorLog)
class ErrorLogAdmin(admin.ModelAdmin):
    list_display = ("pipeline", "message_preview", "occurred_at")
    list_filter = ("pipeline",)

    def message_preview(self, obj):
        return obj.message[:80]
    message_preview.short_description = "Message"