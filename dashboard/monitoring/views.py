from django.shortcuts import render
"""
Internal endpoint called by the ingestion and processing workers to log
each run's outcome. This is what wires PipelineRun/DataFreshness/ErrorLog
to actual pipeline activity, per the Phase 5 spec.
"""
import json
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from .models import PipelineRun, DataFreshness, ErrorLog


@csrf_exempt
def report_run(request):
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "invalid JSON"}, status=400)

    pipeline = payload.get("pipeline")
    status = payload.get("status")  # "SUCCESS" or "FAILURE"
    rows_processed = payload.get("rows_processed", 0)
    rows_rejected = payload.get("rows_rejected", 0)
    source_file = payload.get("source_file", "")
    error_message = payload.get("error_message")

    if not pipeline or not status:
        return JsonResponse({"error": "pipeline and status are required"}, status=400)

    run = PipelineRun.objects.create(
        pipeline=pipeline,
        status=status,
        finished_at=timezone.now(),
        rows_processed=rows_processed,
        rows_rejected=rows_rejected,
        source_file=source_file,
    )

    if status == "SUCCESS":
        DataFreshness.objects.update_or_create(
            pipeline=pipeline,
            defaults={"last_success_at": timezone.now(), "last_row_count": rows_processed},
        )

    if status == "FAILURE" and error_message:
        ErrorLog.objects.create(pipeline_run=run, pipeline=pipeline, message=error_message)

    return JsonResponse({"status": "recorded", "run_id": run.id})

