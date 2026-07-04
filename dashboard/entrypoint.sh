#!/bin/bash
set -e
python manage.py migrate --noinput
python manage.py shell -c "
from django.contrib.auth import get_user_model
import os
User = get_user_model()
username = os.environ.get('DJANGO_SUPERUSER_USERNAME', 'admin')
password = os.environ.get('DJANGO_SUPERUSER_PASSWORD', '#LmtH877x')
email = os.environ.get('DJANGO_SUPERUSER_EMAIL', 'admin@example.com')
user, created = User.objects.get_or_create(username=username, defaults={'email': email, 'is_staff': True, 'is_superuser': True})
user.set_password(password)
user.is_staff = True
user.is_superuser = True
user.save()
print('Superuser ready:', username)
"
exec gunicorn ops_dashboard.wsgi:application --bind 0.0.0.0:${PORT} --workers 2