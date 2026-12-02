"""Production entry point: gunicorn 'wsgi:app' (run workers separately: python -m server.worker)."""
from server.app import create_app
app = create_app()
