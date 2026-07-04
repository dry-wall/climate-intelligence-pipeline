from django.urls import path
from . import views

urlpatterns = [
    path("report-run/", views.report_run, name="report_run"),
]