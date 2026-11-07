"""Genera docs/funciones.pdf: todas las funciones y clases del sistema, explicadas de forma sencilla (RNF-9.6).

Las explicaciones y el diccionario salen de docs/funciones.toml; los nombres y las firmas se leen
del código. Antes de generar se verifica que los dos coincidan.

    python docs/generar_funciones.py              # verifica y genera el PDF
    python docs/generar_funciones.py --verificar  # solo verifica (no necesita reportlab)
"""
import ast
import datetime
import hashlib
import json
import re
import sys
import tomllib
import unicodedata
from pathlib import Path
from xml.sax.saxutils import escape

RAIZ = Path(__file__).resolve().parent.parent
TOML = RAIZ / "docs" / "funciones.toml"
PDF = RAIZ / "docs" / "funciones.pdf"
CARPETAS = ("canasta", "mock_server", "benchmarks")
# {término} o {texto que se ve|término}
_TERMINO = re.compile(r"\{([^{}|]+)(?:\|([^{}]+))?\}")


def inventario() -> dict[str, dict[str, str]]:
    """{archivo: {nombre: firma}} de todas las funciones y clases, en el orden en que aparecen."""
    res = {}
    for carpeta in CARPETAS:
        for ruta in sorted((RAIZ / carpeta).rglob("*.py")):
            elementos: dict[str, str] = {}
            _recorrer(ast.parse(ruta.read_text(encoding="utf-8")), "", elementos)
            res[ruta.relative_to(RAIZ).as_posix()] = elementos
    return res


def _recorrer(nodo: ast.AST, prefijo: str, elementos: dict[str, str]) -> None:
    for hijo in ast.iter_child_nodes(nodo):
        if isinstance(hijo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            nombre = prefijo + hijo.name
            elementos[nombre] = _firma(hijo)
            _recorrer(hijo, nombre + ".", elementos)
        else:
            _recorrer(hijo, prefijo, elementos)


def _firma(n: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> str:
    decoradores = "".join(f"@{ast.unparse(d)} " for d in n.decorator_list)
    if isinstance(n, ast.ClassDef):
        campos = [s.target.id for s in n.body if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)]
        return f"{decoradores}class {n.name}" + (f"   campos: {', '.join(campos)}" if campos else "")
    tipo = "async def" if isinstance(n, ast.AsyncFunctionDef) else "def"
    retorno = f" -> {ast.unparse(n.returns)}" if n.returns else ""
    return f"{decoradores}{tipo} {n.name}({ast.unparse(n.args)}){retorno}"


def _termino(m: re.Match) -> str:
    return (m.group(2) or m.group(1)).lower()


def verificar(datos: dict, codigo: dict[str, dict[str, str]]) -> list[str]:
    """Diferencias entre el .toml y el código. Vacía = el PDF puede cubrir todo."""
    errores = []
    modulos, glosario = datos["modulos"], {t.lower() for t in datos["glosario"]}
    for archivo, elementos in codigo.items():
        if elementos and archivo not in modulos:
            errores.append(f"{archivo}: falta el módulo entero ({', '.join(elementos)})")
            continue
        explicadas = modulos.get(archivo, {}).get("funciones", {})
        errores += [f"{archivo}: falta explicar {n}" for n in elementos if n not in explicadas]
    for archivo, m in modulos.items():
        if archivo not in codigo:
            errores.append(f"{archivo}: el archivo ya no existe")
            continue
        errores += [f"{archivo}: {n} ya no existe en el código" for n in m.get("funciones", {}) if n not in codigo[archivo]]
    textos = [m["resumen"] for m in modulos.values()]
    textos += [t for m in modulos.values() for t in m.get("funciones", {}).values()]
    textos += list(datos["glosario"].values())
    for texto in textos:
        errores += [f"falta «{_termino(t)}» en el glosario" for t in _TERMINO.finditer(texto) if _termino(t) not in glosario]
    return sorted(set(errores))


def huella_contenido(codigo: dict[str, dict[str, str]]) -> str:
    """Cambia si cambian las explicaciones o alguna firma: indica que hay que regenerar el PDF."""
    # Fines de línea unificados: git puede convertirlos a CRLF al clonar en Windows.
    h = hashlib.sha256(TOML.read_text(encoding="utf-8").replace("\r\n", "\n").encode())
    h.update(json.dumps(codigo, sort_keys=True).encode())
    return h.hexdigest()


def _clave_orden(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def _ancla(termino: str) -> str:
    return "g-" + re.sub(r"[^a-z0-9]+", "-", _clave_orden(termino))


def generar(datos: dict, codigo: dict[str, dict[str, str]]) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, PageBreak, PageTemplate,
                                    Paragraph, Spacer, Table, TableStyle)
    from reportlab.platypus.tableofcontents import TableOfContents

    fuentes = Path("C:/Windows/Fonts")
    if (fuentes / "arial.ttf").exists():   # TrueType: tildes, ñ y comillas «» en cualquier visor
        for nombre, archivo in [("Texto", "arial"), ("Texto-B", "arialbd"), ("Texto-I", "ariali"),
                                ("Texto-BI", "arialbi"), ("Codigo", "consola")]:
            pdfmetrics.registerFont(TTFont(nombre, str(fuentes / f"{archivo}.ttf")))
        pdfmetrics.registerFontFamily("Texto", normal="Texto", bold="Texto-B", italic="Texto-I", boldItalic="Texto-BI")
        texto, negrita, codigo_fuente = "Texto", "Texto-B", "Codigo"
    else:
        texto, negrita, codigo_fuente = "Helvetica", "Helvetica-Bold", "Courier"

    azul, gris = colors.HexColor("#1f4e79"), colors.HexColor("#666666")
    est = {
        "titulo": ParagraphStyle("titulo", fontName=negrita, fontSize=24, leading=30, alignment=TA_CENTER,
                                 textColor=azul, spaceAfter=10),
        "subtitulo": ParagraphStyle("subtitulo", fontName=texto, fontSize=12, leading=16, alignment=TA_CENTER,
                                    textColor=gris, spaceAfter=24),
        # keepWithNext: un título nunca queda solo al pie de una página.
        "h1": ParagraphStyle("h1", fontName=negrita, fontSize=15, leading=19, textColor=azul, spaceBefore=6, spaceAfter=2,
                             keepWithNext=1),
        "contenido": ParagraphStyle("contenido", fontName=negrita, fontSize=15, leading=19, textColor=azul, spaceAfter=8),
        "archivo": ParagraphStyle("archivo", fontName=codigo_fuente, fontSize=9, leading=11, textColor=gris, spaceAfter=6,
                                  keepWithNext=1),
        "cuerpo": ParagraphStyle("cuerpo", fontName=texto, fontSize=10.5, leading=14.5, spaceAfter=8),
        "resumen": ParagraphStyle("resumen", fontName=texto, fontSize=10.5, leading=14.5, spaceAfter=8, keepWithNext=1),
        "nombre": ParagraphStyle("nombre", fontName=negrita, fontSize=11, leading=14, spaceBefore=6),
        "firma": ParagraphStyle("firma", fontName=codigo_fuente, fontSize=8, leading=10, textColor=colors.HexColor("#333333")),
        "explicacion": ParagraphStyle("explicacion", fontName=texto, fontSize=10, leading=13.5, leftIndent=10, spaceBefore=3),
        "pendiente": ParagraphStyle("pendiente", fontName=texto, fontSize=10, leading=13, textColor=gris, spaceAfter=10),
        "termino": ParagraphStyle("termino", fontName=texto, fontSize=10, leading=13.5, spaceAfter=5, leftIndent=12,
                                  firstLineIndent=-12),
        "indice1": ParagraphStyle("indice1", fontName=texto, fontSize=10.5, leading=15),
    }

    def con_terminos(t: str) -> str:
        """Escapa el texto y convierte cada {término} en un vínculo al diccionario."""
        return _TERMINO.sub(lambda m: f'<a href="#{_ancla(_termino(m))}" color="#1f4e79"><b><i>{m.group(1)}</i></b></a>',
                            escape(t))

    def caja_firma(firma: str) -> Table:
        tabla = Table([[Paragraph(escape(firma), est["firma"])]], colWidths=[16.4 * cm])
        tabla.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f2f4f7")),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                                   ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        return tabla

    class Documento(BaseDocTemplate):
        def afterFlowable(self, f):
            if isinstance(f, Paragraph) and f.style.name == "h1":
                self.notify("TOCEntry", (0, f.getPlainText(), self.page))

    def pie(canvas, doc):
        canvas.saveState()
        canvas.setFont(texto, 8)
        canvas.setFillColor(gris)
        canvas.drawString(2 * cm, 1.2 * cm, "Canasta Inteligente · Funciones del sistema")
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Página {doc.page}")
        canvas.restoreState()

    modulos, glosario = datos["modulos"], datos["glosario"]
    total = sum(len(codigo[a]) for a in modulos if a in codigo)
    hoy = datetime.date.today().strftime("%d/%m/%Y")

    h: list = [Spacer(1, 3 * cm),
               Paragraph("Canasta Inteligente", est["titulo"]),
               Paragraph(f"Funciones del sistema<br/>{total} funciones y clases · actualizado el {hoy}", est["subtitulo"]),
               Paragraph(
                   "Este documento explica, en palabras simples, cada función y cada clase del programa, agrupadas por "
                   "archivo y en el orden del recorrido de los datos: configuración y contratos, ingesta (descargas, "
                   "lectura, normalización, escritura), consultas, línea de comandos y servidor mock; al final, los "
                   "módulos que todavía no tienen funciones. Los tests no se incluyen.", est["cuerpo"]),
               Paragraph(
                   "De cada una se muestra el <b>nombre</b> (si está dentro de una clase u otra función, con un punto: "
                   "<font name='%s'>Escritor.guardar_lote</font>), su <b>firma</b> en el recuadro gris (qué recibe y qué "
                   "devuelve, tal como está en el código) y qué hace. Las palabras en <font color='#1f4e79'><b><i>azul, "
                   "negrita y cursiva</i></b></font> son términos técnicos: están en el <b>diccionario</b> del final y, "
                   "en el PDF, se puede hacer clic sobre ellas." % codigo_fuente, est["cuerpo"]),
               Paragraph("Las firmas se leen del código cada vez que se genera el documento, así que siempre coinciden "
                         "con la versión actual.", est["cuerpo"]),
               PageBreak(),
               Paragraph("Contenido", est["contenido"])]
    indice = TableOfContents()
    indice.levelStyles = [est["indice1"]]
    h += [indice, PageBreak()]

    for archivo, m in modulos.items():
        h += [Paragraph(escape(m["titulo"]), est["h1"]),
              Paragraph(archivo, est["archivo"]),
              Paragraph(con_terminos(m["resumen"]), est["resumen"])]
        if "pendiente" in m:
            h.append(Paragraph(f"Todavía sin funciones: se implementa en {escape(m['pendiente'])}.", est["pendiente"]))
            continue
        for nombre, firma in codigo[archivo].items():
            h.append(KeepTogether([Paragraph(escape(nombre), est["nombre"]),
                                   caja_firma(firma),
                                   Paragraph(con_terminos(m["funciones"][nombre]), est["explicacion"])]))
        h.append(Spacer(1, 14))

    h += [PageBreak(), Paragraph("Diccionario", est["h1"]),
          Paragraph("Términos técnicos usados en este documento, en orden alfabético.", est["archivo"])]
    for termino in sorted(glosario, key=_clave_orden):
        h.append(Paragraph(f'<a name="{_ancla(termino)}"/><b>{escape(termino)}</b>: {con_terminos(glosario[termino])}',
                           est["termino"]))

    doc = Documento(str(PDF), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm,
                    bottomMargin=2 * cm, title="Canasta Inteligente: funciones del sistema",
                    author="Canasta Inteligente", keywords=f"huella:{huella_contenido(codigo)}")
    marco = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="normal")
    doc.addPageTemplates([PageTemplate(id="pagina", frames=[marco], onPage=pie)])
    doc.multiBuild(h)


def main() -> None:
    datos = tomllib.loads(TOML.read_text(encoding="utf-8"))
    codigo = inventario()
    errores = verificar(datos, codigo)
    if errores:
        print("docs/funciones.toml no coincide con el código:")
        print("\n".join(f"  - {e}" for e in errores))
        sys.exit(1)
    if "--verificar" in sys.argv:
        print("OK: todas las funciones están explicadas.")
        return
    generar(datos, codigo)
    print(f"Generado {PDF.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
