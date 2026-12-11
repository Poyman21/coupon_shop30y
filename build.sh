#!/usr/bin/env bash
# Render build: install, collect static files, migrate, create the first admin (from env, once).
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python manage.py ensure_admin
