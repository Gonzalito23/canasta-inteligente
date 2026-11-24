"""Levanta la página y la API: python -m canasta.web  (http://127.0.0.1:8000)."""
import uvicorn

from canasta.config import DB_PATH, WEB_HOST, WEB_PUERTO
from canasta.db.inicial import restaurar_base

if __name__ == "__main__":  # obligatorio en Windows (spawn)
    if restaurar_base(DB_PATH):
        print("Base de datos inicial lista.")
    uvicorn.run("canasta.web.app:app", host=WEB_HOST, port=WEB_PUERTO)
