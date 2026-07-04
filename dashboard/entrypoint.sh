#!/bin/bash
set -e
python manage.py migrate --noinput
exec gunicorn ops_dashboard.wsgi:application --bind 0.0.0.0:${PORT} --workers 2