"""docs/funciones.pdf explica todas las funciones del sistema y está al día con el código (RNF-9.6)."""
import importlib.util
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("generar_funciones", RAIZ / "docs" / "generar_funciones.py")
generar_funciones = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(generar_funciones)


def test_todas_las_funciones_estan_explicadas():
    datos = tomllib.loads(generar_funciones.TOML.read_text(encoding="utf-8"))
    errores = generar_funciones.verificar(datos, generar_funciones.inventario())
    assert not errores, "Completar docs/funciones.toml:\n" + "\n".join(errores)


def test_pdf_actualizado():
    huella = generar_funciones.huella_contenido(generar_funciones.inventario())
    assert f"huella:{huella}".encode() in generar_funciones.PDF.read_bytes(), (
        "docs/funciones.pdf está desactualizado: correr python docs/generar_funciones.py")
