from django.db import models
from django.utils import timezone
from datetime import timedelta


class PipelineRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = "RUNNING", "Running"
        SUCCESS = "SUCCESS", "Success"
        FAILURE = "FAILURE", "Failure"

    class Pipeline(models.TextChoices):
        INGESTION = "ingestion", "Ingestion Worker"
        PROCESSING = "processing", "Processing Subscriber"

    pipeline = models.CharField(max_length=20, choices=Pipeline.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    rows_processed = models.IntegerField(default=0)
    rows_rejected = models.IntegerField(default=0)
    source_file = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"{self.pipeline} · {self.status} @ {self.started_at:%Y-%m-%d %H:%M}"

    class Meta:
        ordering = ["-started_at"]


class DataFreshness(models.Model):
    pipeline = models.CharField(max_length=20, unique=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_row_count = models.IntegerField(default=0)
    expected_frequency_hours = models.IntegerField(default=6)

    @property
    def is_stale(self) -> bool:
        if not self.last_success_at:
            return True
        return timezone.now() - self.last_success_at > timedelta(hours=self.expected_frequency_hours)

    def __str__(self):
        return f"{self.pipeline} · last success {self.last_success_at}"


class ErrorLog(models.Model):
    pipeline_run = models.ForeignKey(
        PipelineRun, on_delete=models.CASCADE, related_name="errors", null=True, blank=True
    )
    pipeline = models.CharField(max_length=20)
    message = models.TextField()
    traceback = models.TextField(blank=True)
    occurred_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.pipeline} error @ {self.occurred_at:%Y-%m-%d %H:%M}"

    class Meta:
        ordering = ["-occurred_at"]