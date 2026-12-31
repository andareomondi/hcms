# HCMS application image. The database is NOT in this image: point DB_HOST at PostgreSQL
# (a separate droplet, a managed database, or the optional `db` service in docker-compose.yml).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --system hcms && useradd --system --gid hcms --home /app hcms

# GPG is needed to encrypt the daily database backups (django-dbbackup calls the gpg program).
RUN apt-get update \
    && apt-get install -y --no-install-recommends gnupg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Collect static files at build time. The placeholder values (secret key and database settings) are used
# only for this step and are never stored in the image. Collecting static files does not touch the database.
# Real runs must supply DJANGO_SECRET_KEY and the DB_* settings from .env.
RUN DJANGO_SECRET_KEY=build-only-not-secret DJANGO_DEBUG=0 \
    DB_NAME=build DB_USER=build DB_PASSWORD=build DB_HOST=localhost DB_PORT=5432 \
    python manage.py collectstatic --noinput \
    && mkdir -p /app/private_media /app/data_backups \
    && chown -R hcms:hcms /app/private_media /app/data_backups

USER hcms

EXPOSE 8000

# Migrations are a separate, deliberate step: see README, "Deploying the image".
CMD ["gunicorn", "hospital_system.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-"]
