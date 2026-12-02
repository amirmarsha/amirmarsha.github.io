"""Start AI Photo Studio: web server + embedded processing workers.

    python run.py                 # http://localhost:8000
Environment variables: see server/config.py and README.md
"""
import os
from server import config
from server.worker import start_workers
from server.app import create_app

if __name__ == "__main__":
    if config.EMBEDDED_WORKERS:
        start_workers(config.WORKERS)       # fork workers before the web server starts threads
    app = create_app()
    port = int(os.environ.get("PORT", "8000"))
    print(f"AI Photo Studio running on http://0.0.0.0:{port}  (workers: {config.WORKERS if config.EMBEDDED_WORKERS else 'external'})")
    app.run(host="0.0.0.0", port=port, threaded=True, debug=False, use_reloader=False)
