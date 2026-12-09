#!/usr/bin/env bash
# Runs on the live server at every deploy (Render "Build Command": ./build.sh).
set -o errexit

pip install -r requirements.txt
python manage.py build_translations
python manage.py collectstatic --no-input
python manage.py migrate --no-input

# First deploy: create the admin login from DJANGO_SUPERUSER_USERNAME /
# DJANGO_SUPERUSER_EMAIL / DJANGO_SUPERUSER_PASSWORD (skipped once it exists).
if [ -n "${DJANGO_SUPERUSER_USERNAME:-}" ] && [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
    python manage.py createsuperuser --no-input || echo "Admin user already exists - skipped."
fi
