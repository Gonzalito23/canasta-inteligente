"""La base que trae el repositorio (data/canasta-inicial.zip): permite usar el sistema apenas se
descarga, sin bajar los archivos de SEPA."""
import shutil
import tempfile
import zipfile
from pathlib import Path

from canasta.config import BASE_INICIAL, DB_PATH, DB_PRINCIPAL
from canasta.db.conexion import conectar

NOMBRE_EN_ZIP = "canasta.db"


def restaurar_base(db_path: Path = DB_PATH) -> bool:
    """Si la base principal todavía no existe, la crea desde el paquete del repositorio. Devuelve
    si la creó. Nunca pisa una base existente ni toca las bases propias de --db, tests y benchmarks."""
    if db_path != DB_PRINCIPAL or db_path.exists() or not BASE_INICIAL.exists():
        return False
    db_path.parent.mkdir(parents=True, exist_ok=True)
    parcial = db_path.with_name(db_path.name + ".parcial")  # si se corta, no queda una base a medias
    try:
        with zipfile.ZipFile(BASE_INICIAL) as z, z.open(NOMBRE_EN_ZIP) as entrada, parcial.open("wb") as salida:
            shutil.copyfileobj(entrada, salida)
        parcial.replace(db_path)
    except (zipfile.BadZipFile, KeyError) as e:
        raise SystemExit(f"{BASE_INICIAL} está dañado: volvé a descargar el repositorio.") from e
    finally:
        parcial.unlink(missing_ok=True)
    return True


def empaquetar_base(db_path: Path = DB_PATH, destino: Path = BASE_INICIAL) -> int:
    """Guarda una copia compacta y comprimida de la base en `destino` y devuelve su tamaño en bytes."""
    if not db_path.exists():
        raise SystemExit(f"No existe {db_path}; corré primero: python -m canasta ingesta")
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destino.parent) as carpeta:
        copia, parcial = Path(carpeta) / NOMBRE_EN_ZIP, Path(carpeta) / "paquete.zip"
        con = conectar(db_path)
        try:
            con.execute("VACUUM INTO ?", (str(copia),))  # incluye lo que siga en el WAL, sin espacio libre
        finally:
            con.close()
        with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.write(copia, NOMBRE_EN_ZIP)
        parcial.replace(destino)
    return destino.stat().st_size
