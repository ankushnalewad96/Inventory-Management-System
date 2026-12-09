release: python manage.py migrate --no-input
web: gunicorn pharmacy.wsgi:application --workers 3 --timeout 60
