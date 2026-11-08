"""Levanta la página y la API: python -m canasta.web  (http://127.0.0.1:8000)."""
import uvicorn

from canasta.config import WEB_HOST, WEB_PUERTO

if __name__ == "__main__":  # obligatorio en Windows (spawn)
    uvicorn.run("canasta.web.app:app", host=WEB_HOST, port=WEB_PUERTO)
