"""Genera la version Markdown de cada pagina publica de clynia.es, para asistentes de IA.

Que hace:
  1. Lee las URLs de sitemap.xml (solo lo publico e indexable; nada de cuestionarios).
  2. Para cada una saca el contenido de <main> y lo convierte a Markdown limpio:
     sin menus, formularios, botones, iconos ni el asistente de voz.
  3. Lo guarda junto al HTML: /perdida-de-peso -> /perdida-de-peso.md,
     /blog/que-es-el-glp1 -> /blog/que-es-el-glp1.md, / -> /index.md, /blog -> /blog.md.
  4. Escribe llms-full.txt con todas las paginas seguidas.
  5. Anade en el <head> de cada HTML un <link rel="alternate" type="text/markdown">.

Cuando usarlo: SIEMPRE que se cambie el texto de una pagina publica o se anada una al sitemap.
  python _tools/generar-md.py
Despues: commit y push a main (los .md se publican como el resto de la web).

Requiere: pip install beautifulsoup4 markdownify
"""
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment
from markdownify import MarkdownConverter

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://clynia.es"

# Lo que no aporta nada a quien lee el texto.
QUITAR = [
    "script", "style", "noscript", "svg", "button", "form", "input", "select",
    "textarea", "dialog", "iframe", "video", "audio", "picture", "img", "template",
    "nav.breadcrumb", "nav.toc", ".share", "[data-cla-esfera]", "[hidden]",
    ".topnav", ".site-footer",
]

INVISIBLES = re.compile("[​‌‍‎‏⁠﻿­]")


def url_a_ficheros(url):
    """Devuelve (html, md) para una URL del sitemap."""
    ruta = url.replace(SITE, "").strip("/")
    if ruta == "":
        return ROOT / "index.html", ROOT / "index.md"
    if (ROOT / ruta).is_dir():
        return ROOT / ruta / "index.html", ROOT / f"{ruta}.md"
    return ROOT / f"{ruta}.html", ROOT / f"{ruta}.md"


def md_url(url):
    ruta = url.replace(SITE, "").strip("/")
    return f"{SITE}/{ruta or 'index'}.md"


class Conversor(MarkdownConverter):
    def __init__(self, base, **kw):
        super().__init__(**kw)
        self.base = base

    def convert_a(self, el, text, *args, **kwargs):
        href = el.get("href", "")
        if href.startswith("#") or href.startswith("javascript:") or not text.strip():
            return text
        href = urljoin(self.base, href)
        if href.startswith(SITE):
            href = re.sub(r"\.html(?=$|[#?])", "", href)
        if "\n" in text.strip():
            # Tarjeta entera enlazada: el texto va suelto y el enlace debajo.
            return f"\n\n{text.strip()}\n\n[Ver la pagina]({href})\n\n"
        el["href"] = href
        return super().convert_a(el, text, *args, **kwargs)

    def convert_summary(self, el, text, *args, **kwargs):
        return f"\n\n**{text.strip()}**\n\n"


def fecha_git(fichero):
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%cs", "--", str(fichero)],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.strip()
        return out or None
    except Exception:
        return None


def convertir(url):
    html_path, md_path = url_a_ficheros(url)
    sopa = BeautifulSoup(html_path.read_text(encoding="utf-8"), "html.parser")

    titulo = (sopa.title.get_text(strip=True) if sopa.title else "").replace('"', "'")
    desc_tag = sopa.find("meta", attrs={"name": "description"})
    descripcion = (desc_tag.get("content", "") if desc_tag else "").replace('"', "'")

    main = sopa.find("main")
    if main is None:
        raise SystemExit(f"{html_path} no tiene <main>")
    for c in main.find_all(string=lambda t: isinstance(t, Comment)):
        c.extract()
    for sel in QUITAR:
        for el in main.select(sel):
            el.decompose()
    for el in main.select('[aria-hidden="true"]'):
        el.decompose()
    # Numero de paso pintado dentro de un <ol>: el propio Markdown ya numera.
    for li in main.select("ol > li"):
        hijo = li.find(True, recursive=False)
        if hijo is not None and hijo.get_text(strip=True).isdigit():
            hijo.decompose()
    # Piezas en linea pegadas en el HTML (se separan con CSS): un espacio entre ellas.
    for el in main.find_all(["span", "small", "strong", "b", "em"]):
        if el.next_sibling is not None and getattr(el.next_sibling, "name", None):
            el.insert_after(" ")
    for el in main.find_all("small"):
        prev = el.previous_sibling
        if isinstance(prev, str) and prev and not prev[-1].isspace():
            el.insert_before(" ")

    base = url if url.endswith("/") else url.rsplit("/", 1)[0] + "/"
    cuerpo = Conversor(base, heading_style="ATX", bullets="-", strip=["span"]).convert_soup(main)
    cuerpo = INVISIBLES.sub("", cuerpo).replace(" ", " ")
    cuerpo = re.sub(r"[ \t]+\n", "\n", cuerpo)
    cuerpo = re.sub(r"\n{3,}", "\n\n", cuerpo).strip()

    cabecera = ["---", f'title: "{titulo}"']
    if descripcion:
        cabecera.append(f'description: "{descripcion}"')
    cabecera.append(f"url: {url}")
    fecha = fecha_git(html_path)
    if fecha:
        cabecera.append(f"updated: {fecha}")
    cabecera.append("---")

    texto = "\n".join(cabecera) + "\n\n" + cuerpo + "\n"
    md_path.write_text(texto, encoding="utf-8", newline="\n")
    return html_path, md_path, titulo, texto


def enlazar_alternate(html_path, url):
    """Anade <link rel="alternate" type="text/markdown"> tras el canonical, una sola vez."""
    contenido = html_path.read_text(encoding="utf-8")
    enlace = f'<link rel="alternate" type="text/markdown" href="{md_url(url)}" />'
    if 'type="text/markdown"' in contenido:
        contenido2 = re.sub(r'<link rel="alternate" type="text/markdown"[^>]*>', enlace, contenido)
    else:
        m = re.search(r'([ \t]*)<link rel="canonical"[^>]*>', contenido)
        if not m:
            print(f"  aviso: {html_path.name} sin canonical, no enlazo el .md")
            return
        contenido2 = contenido[: m.end()] + "\n" + m.group(1) + enlace + contenido[m.end():]
    if contenido2 != contenido:
        html_path.write_text(contenido2, encoding="utf-8", newline="")


def main():
    sitemap = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    urls = re.findall(r"<loc>([^<]+)</loc>", sitemap)
    if not urls:
        sys.exit("sitemap.xml sin URLs")

    piezas = []
    for url in urls:
        html_path, md_path, titulo, texto = convertir(url)
        enlazar_alternate(html_path, url)
        piezas.append(texto)
        print(f"  {md_path.relative_to(ROOT).as_posix():55} {len(texto):>6} car.")

    llms = (ROOT / "llms.txt").read_text(encoding="utf-8").strip()
    full = (
        llms
        + "\n\n# Contenido completo de clynia.es\n\n"
        + "Todas las paginas publicas de clynia.es en Markdown, una detras de otra. "
        + "Cada una indica su URL original.\n\n"
        + "\n\n".join(piezas)
    )
    (ROOT / "llms-full.txt").write_text(full, encoding="utf-8", newline="\n")
    print(f"\n{len(urls)} paginas. llms-full.txt: {len(full)} caracteres.")


if __name__ == "__main__":
    main()
