"""Production WSGI server runner for Windows Server + IIS reverse proxy (Waitress)."""
import os

from dotenv import load_dotenv
from waitress import serve

load_dotenv()
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

from config.wsgi import application  # noqa: E402

if __name__ == "__main__":
    host = os.getenv("WAITRESS_HOST", "127.0.0.1")
    port = int(os.getenv("WAITRESS_PORT", "8000"))
    threads = int(os.getenv("WAITRESS_THREADS", "8"))
    serve(application, host=host, port=port, threads=threads)
