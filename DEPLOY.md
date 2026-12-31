# Deploying PharmaGuard AI

Do not put real patient data on a server until the legal and security checks are done.

1. Pick a host that runs Python and PostgreSQL with HTTPS.
2. Install: `pip install -r requirements-production.txt`
3. Set environment variables: `PRODUCTION=True`, `DEBUG=False`, a new long `SECRET_KEY`,
   `ALLOWED_HOSTS=yourdomain`, `CSRF_TRUSTED_ORIGINS=https://yourdomain`,
   `DATABASE_ENGINE=postgresql`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`.
   Behind a proxy that handles HTTPS, also set `BEHIND_PROXY=True`.
4. Run: `python manage.py migrate`, `python manage.py collectstatic --noinput`,
   `python manage.py check --deploy`
5. Start: `gunicorn config.wsgi`
6. Schedule `pg_dump` backups, store them off the server, and test a restore.

Moving existing SQLite data needs a separate, rehearsed step. Back up `db.sqlite3` first.
