"""Tela finta con gli stessi comandi di reportlab usati per disegnare gli schemi, che scrive un file .odg
(LibreOffice Draw) modificabile dal tecnico: fili come linee spezzate, testi come caselle di testo,
disegni dei prodotti come immagini incorporate."""
from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

CM = 2.54 / 72          # punti -> cm


def _hex(col) -> str:
    try:
        return f"#{round(col.red * 255):02x}{round(col.green * 255):02x}{round(col.blue * 255):02x}"
    except AttributeError:
        return "#000000"


class _Percorso:
    def __init__(self):
        self.pezzi: list[list] = []

    def moveTo(self, x, y):  # noqa: N802 - stessi nomi di reportlab
        self.pezzi.append([(x, y)])

    def lineTo(self, x, y):  # noqa: N802
        self.pezzi[-1].append((x, y))

    def close(self):
        if self.pezzi and self.pezzi[-1]:
            self.pezzi[-1].append(self.pezzi[-1][0])


class TelaODG:
    def __init__(self, file: Path, pagesize=(842, 595)):
        self.file, (self.w, self.h) = Path(file), pagesize
        self.forme: list[str] = []
        self.stili: dict[tuple, str] = {}
        self.immagini: dict[str, str] = {}
        self.tratto, self.riemp, self.spessore, self.trattino = "#000000", "#000000", 1.0, False
        self.font, self.dim = "Helvetica", 10.0
        self.ruotato = 0

    # stato
    def setStrokeColor(self, c):  # noqa: N802
        self.tratto = _hex(c)

    def setFillColor(self, c):  # noqa: N802
        self.riemp = _hex(c)
        self.trasparente = getattr(c, "alpha", 1) < 0.5

    def setLineWidth(self, w):  # noqa: N802
        self.spessore = w

    def setDash(self, *a):  # noqa: N802
        self.trattino = bool(a and a[0])

    def setFont(self, nome, dim):  # noqa: N802
        self.font, self.dim = nome, dim

    def saveState(self):  # noqa: N802
        pass

    def restoreState(self):  # noqa: N802
        self.ruotato = 0

    def translate(self, *a):
        pass

    def rotate(self, g):
        self.ruotato = g           # solo la scritta BOZZA di sfondo: nel .odg non serve

    def showPage(self):  # noqa: N802
        pass

    # utilità
    def _x(self, x):
        return f"{x * CM:.3f}cm"

    def _y(self, y):
        return f"{(self.h - y) * CM:.3f}cm"

    def _stile(self, tratto: bool, riempi: bool) -> str:
        k = (self.tratto if tratto else None, self.riemp if riempi else None, round(self.spessore, 2),
             self.trattino and tratto)
        if k not in self.stili:
            n = f"gr{len(self.stili) + 1}"
            linea = ('draw:stroke="dash" draw:stroke-dash="Tratteggio"' if k[3] else 'draw:stroke="solid"') \
                if tratto else 'draw:stroke="none"'
            self.stili[k] = n
            self.forme_stili = getattr(self, "forme_stili", [])
            self.forme_stili.append(
                f'<style:style style:name="{n}" style:family="graphic"><style:graphic-properties {linea} '
                f'svg:stroke-color="{k[0] or "#000000"}" svg:stroke-width="{k[2] * CM:.3f}cm" '
                + (f'draw:fill="solid" draw:fill-color="{k[1]}"' if riempi else 'draw:fill="none"')
                + ' draw:textarea-vertical-align="middle"/></style:style>')
        return self.stili[k]

    # forme
    def line(self, x1, y1, x2, y2):
        self.forme.append(f'<draw:line draw:style-name="{self._stile(True, False)}" svg:x1="{self._x(x1)}" '
                          f'svg:y1="{self._y(y1)}" svg:x2="{self._x(x2)}" svg:y2="{self._y(y2)}"><text:p/></draw:line>')

    def _box(self, tag, x0, y0, x1, y1, stroke, fill, extra=""):
        xa, xb, ya, yb = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        self.forme.append(f'<draw:{tag} draw:style-name="{self._stile(bool(stroke), bool(fill))}" '
                          f'svg:x="{self._x(xa)}" svg:y="{self._y(yb)}" svg:width="{(xb - xa) * CM:.3f}cm" '
                          f'svg:height="{(yb - ya) * CM:.3f}cm" {extra}><text:p/></draw:{tag}>')

    def rect(self, x, y, w, h, stroke=1, fill=0):
        self._box("rect", x, y, x + w, y + h, stroke, fill)

    def roundRect(self, x, y, w, h, r, stroke=1, fill=0):  # noqa: N802
        self._box("rect", x, y, x + w, y + h, stroke, fill, f'draw:corner-radius="{r * CM:.3f}cm"')

    def circle(self, x, y, r, stroke=1, fill=0):
        self._box("ellipse", x - r, y - r, x + r, y + r, stroke, fill)

    def ellipse(self, x1, y1, x2, y2, stroke=1, fill=0):
        self._box("ellipse", x1, y1, x2, y2, stroke, fill)

    def beginPath(self):  # noqa: N802
        return _Percorso()

    def drawPath(self, p, stroke=1, fill=0):  # noqa: N802
        for pezzo in p.pezzi:
            if len(pezzo) < 2:
                continue
            q = [(round(x * CM * 1000), round((self.h - y) * CM * 1000)) for x, y in pezzo]
            x0, y0 = min(a for a, _ in q), min(b for _, b in q)
            lw, lh = max(max(a for a, _ in q) - x0, 1), max(max(b for _, b in q) - y0, 1)
            punti = " ".join(f"{a - x0},{b - y0}" for a, b in q)
            chiuso = fill and pezzo[0] == pezzo[-1]
            tag = "polygon" if chiuso else "polyline"
            self.forme.append(
                f'<draw:{tag} draw:style-name="{self._stile(bool(stroke), bool(chiuso))}" svg:x="{x0 / 1000:.3f}cm" '
                f'svg:y="{y0 / 1000:.3f}cm" svg:width="{lw / 1000:.3f}cm" svg:height="{lh / 1000:.3f}cm" '
                f'svg:viewBox="0 0 {lw} {lh}" draw:points="{punti}"><text:p/></draw:{tag}>')

    def _testo(self, x, y, t, allinea):
        if self.ruotato or getattr(self, "trasparente", False):
            return
        larg = max(len(t) * self.dim * 0.64, self.dim) + 4
        x0 = {"start": x - 1, "center": x - larg / 2, "end": x - larg + 1}[allinea]
        alto = y + self.dim * 0.95
        grassetto = "Bold" in self.font
        k = ("t", self.riemp, self.dim, grassetto, allinea)
        if k not in self.stili:
            n = f"P{len(self.stili) + 1}"
            self.stili[k] = n
            self.forme_stili = getattr(self, "forme_stili", [])
            self.forme_stili.append(
                f'<style:style style:name="{n}" style:family="paragraph"><style:paragraph-properties '
                f'fo:text-align="{allinea}"/><style:text-properties fo:font-size="{self.dim:.1f}pt" '
                f'fo:color="{self.riemp}" style:font-name="Liberation Sans" fo:font-family="\'Liberation Sans\'"'
                + (' fo:font-weight="bold"' if grassetto else "") + "/></style:style>")
        self.forme.append(
            f'<draw:frame draw:style-name="testo" svg:x="{self._x(x0)}" svg:y="{self._y(alto)}" '
            f'svg:width="{larg * CM:.3f}cm" svg:height="{self.dim * 1.25 * CM:.3f}cm"><draw:text-box>'
            f'<text:p text:style-name="{self.stili[k]}">{escape(str(t))}</text:p></draw:text-box></draw:frame>')

    def drawString(self, x, y, t):  # noqa: N802
        self._testo(x, y, t, "start")

    def drawCentredString(self, x, y, t):  # noqa: N802
        self._testo(x, y, t, "center")

    def drawRightString(self, x, y, t):  # noqa: N802
        self._testo(x, y, t, "end")

    def drawImage(self, img, x, y, w, h, **_):  # noqa: N802
        f = Path(getattr(img, "fileName", "") or str(img))
        if not f.exists():
            return
        nome = self.immagini.setdefault(str(f), f"Pictures/img{len(self.immagini) + 1}{f.suffix.lower()}")
        self.forme.append(
            f'<draw:frame draw:style-name="immagine" svg:x="{self._x(x)}" svg:y="{self._y(y + h)}" '
            f'svg:width="{w * CM:.3f}cm" svg:height="{h * CM:.3f}cm"><draw:image xlink:href="{nome}" '
            'xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"><text:p/></draw:image></draw:frame>')

    # file
    def save(self):
        ns = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
              'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
              'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
              'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
              'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
              'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
              'xmlns:xlink="http://www.w3.org/1999/xlink" office:version="1.2"')
        stili = (
            '<style:style style:name="testo" style:family="graphic"><style:graphic-properties draw:stroke="none" '
            'draw:fill="none" fo:padding-top="0cm" fo:padding-bottom="0cm" fo:padding-left="0cm" '
            'fo:padding-right="0cm" draw:auto-grow-height="false" draw:auto-grow-width="false" '
            'fo:wrap-option="no-wrap"/></style:style>'
            '<style:style style:name="immagine" style:family="graphic"><style:graphic-properties '
            'draw:stroke="none" draw:fill="none"/></style:style>' + "".join(getattr(self, "forme_stili", [])))
        content = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ns}>'
                   f'<office:automatic-styles>{stili}</office:automatic-styles><office:body><office:drawing>'
                   '<draw:page draw:name="Schema" draw:master-page-name="Standard">'
                   + "".join(self.forme) + "</draw:page></office:drawing></office:body></office:document-content>")
        styles = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-styles {ns}><office:styles>'
                  '<draw:stroke-dash draw:name="Tratteggio" draw:style="rect" draw:dots1="1" '
                  'draw:dots1-length="0.1cm" draw:distance="0.08cm"/></office:styles>'
                  '<office:automatic-styles><style:page-layout style:name="PM1"><style:page-layout-properties '
                  f'fo:page-width="{self.w * CM:.3f}cm" fo:page-height="{self.h * CM:.3f}cm" '
                  'style:print-orientation="landscape" fo:margin-top="0cm" fo:margin-bottom="0cm" '
                  'fo:margin-left="0cm" fo:margin-right="0cm"/></style:page-layout></office:automatic-styles>'
                  '<office:master-styles><style:master-page style:name="Standard" style:page-layout-name="PM1"/>'
                  '</office:master-styles></office:document-styles>')
        voci = "".join(f'<manifest:file-entry manifest:full-path="{n}" manifest:media-type=""/>'
                       for n in self.immagini.values())
        manifest = ('<?xml version="1.0" encoding="UTF-8"?><manifest:manifest '
                    'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
                    '<manifest:file-entry manifest:full-path="/" '
                    'manifest:media-type="application/vnd.oasis.opendocument.graphics"/>'
                    '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                    '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
                    + voci + "</manifest:manifest>")
        with zipfile.ZipFile(self.file, "w") as z:
            z.writestr("mimetype", "application/vnd.oasis.opendocument.graphics", zipfile.ZIP_STORED)
            z.writestr("content.xml", content, zipfile.ZIP_DEFLATED)
            z.writestr("styles.xml", styles, zipfile.ZIP_DEFLATED)
            z.writestr("META-INF/manifest.xml", manifest, zipfile.ZIP_DEFLATED)
            for orig, nome in self.immagini.items():
                z.write(orig, nome, zipfile.ZIP_DEFLATED)
