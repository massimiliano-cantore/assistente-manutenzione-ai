"""Disegni dei dispositivi nello stile degli schemi di connessione l'azienda (reportlab, a tratto).

Ogni funzione disegna il dispositivo dentro il riquadro (x, y, w, h), y = lato basso.
Se per un prodotto esiste un'immagine vera (disegno ritagliato da uno schema esistente in
<DatiAzienda>/collegamenti/disegni/<codice>.png, oppure la vista 3D del PDM) si usa quella.
"""
from __future__ import annotations

from reportlab.lib import colors

BLU = colors.Color(0.35, 0.55, 0.8)
TIPI = ("fusibile", "diodo",
        "scheda", "alimentatore", "batteria", "rele", "pulsante", "serratura", "elettropistone", "elettromaniglia",
        "sensore", "lettore", "semaforo", "altro")


def scheda(c, x, y, w, h):
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.8)
    c.rect(x, y, w, h)
    c.setFillColor(BLU)
    for i, (dx, dy, r) in enumerate([(0.25, 0.55, 0.09), (0.42, 0.5, 0.1), (0.58, 0.5, 0.1), (0.32, 0.75, 0.06),
                                     (0.3, 0.25, 0.07), (0.45, 0.25, 0.07)]):
        c.ellipse(x + w * (dx - r), y + h * (dy - r * 1.1), x + w * (dx + r), y + h * (dy + r * 1.1), fill=1,
                  stroke=0 if i % 2 else 1)
    c.setFillColor(colors.black)
    for dx in (0.72, 0.84):
        c.rect(x + w * dx, y + h * 0.55, 6, 5, fill=1)
    c.setFillColor(colors.white)
    c.rect(x + w * 0.66, y + h * 0.45, 8, 20, fill=1)
    for k in range(5):
        c.circle(x + w * 0.62 + k * 7, y + h * 0.85, 2.2, fill=0)
    c.setFillColor(colors.black)


def alimentatore(c, x, y, w, h):
    c.setStrokeColor(colors.black)
    c.rect(x, y, w * 0.8, h)
    r = min(w * 0.8 / 12, h / 20)
    nx, ny = int(w * 0.8 // (2.1 * r)), int(h // (2.1 * r))
    for i in range(nx):
        for j in range(ny):
            c.circle(x + r * 1.1 + i * 2.1 * r, y + r * 1.1 + j * 2.1 * r, r, fill=0)
    c.setStrokeColor(colors.Color(0.2, 0.35, 0.7))
    c.rect(x + w * 0.8, y, w * 0.2, h)
    c.setStrokeColor(colors.black)


def batteria(c, x, y, w, h):
    d = h * 0.25
    p = c.beginPath()
    p.moveTo(x, y + h - d)
    p.lineTo(x + w - d, y + h)
    p.lineTo(x + w, y + h - d * 0.5)
    p.lineTo(x + w, y + d * 0.5)
    p.lineTo(x + d, y)
    p.lineTo(x, y + d * 0.5)
    p.close()
    c.drawPath(p, stroke=1, fill=0)
    c.line(x, y + h - d, x + d, y + h - d * 1.5)
    c.line(x + d, y + h - d * 1.5, x + w, y + h - d * 0.5)
    c.line(x + d, y + h - d * 1.5, x + d, y)
    for k in (0.35, 0.6):
        c.rect(x + w * k, y + h * 0.78, 10, 5)


def rele(c, x, y, w, h):
    """Relè come nei vostri schemi: riquadro tratteggiato, bobina (rettangolo con la diagonale) e contatto in
    scambio COM / N.A. / N.C. collegati da una linea tratteggiata. y = lato basso."""
    from reportlab.lib import colors as col
    c.setDash(1, 2)
    c.setStrokeColor(col.Color(0.2, 0.2, 0.6))
    c.rect(x, y, w, h)
    c.setDash()
    c.setStrokeColor(col.black)
    top, bot = y + h, y
    # bobina: A1 in alto, A2 in basso
    bx = x + w * 0.22
    c.line(bx, top, bx, y + h * 0.68)
    c.line(bx, y + h * 0.32, bx, bot)
    c.setFillColor(col.Color(0.15, 0.25, 0.9))
    c.rect(bx - w * 0.1, y + h * 0.32, w * 0.2, h * 0.36, fill=1)
    c.setFillColor(col.black)
    c.line(bx - w * 0.12, y + h * 0.3, bx + w * 0.12, y + h * 0.7)
    # contatto: COM in basso, N.A. in alto a sinistra, N.C. in alto a destra; lama a riposo su N.C.
    cx, na, nc = x + w * 0.68, x + w * 0.52, x + w * 0.84
    c.line(cx, bot, cx, y + h * 0.35)
    c.line(na, top, na, y + h * 0.68)
    c.line(nc, top, nc, y + h * 0.68)
    c.line(cx, y + h * 0.35, nc, y + h * 0.66)
    c.circle(cx, y + h * 0.35, 1.5, fill=1)
    c.setDash(2, 2)
    c.line(bx + w * 0.1, y + h * 0.5, cx + (nc - cx) * 0.5, y + h * 0.5)
    c.setDash()
    c.setFont("Helvetica-Bold", 8)
    c.drawString(bx + w * 0.12, y + h * 0.52, "R")


def pulsante(c, x, y, w, h):
    yy = y + h * 0.4
    c.circle(x + w * 0.25, yy, 5, fill=0)
    c.circle(x + w * 0.75, yy, 5, fill=0)
    c.line(x + w * 0.2, yy + 14, x + w * 0.8, yy + 14)
    c.line(x + w * 0.5, yy + 14, x + w * 0.5, yy + 22)


def serratura(c, x, y, w, h):
    fy = y + h * 0.35
    c.rect(x, fy, w, h * 0.3)
    c.rect(x + w * 0.05, fy + h * 0.06, w * 0.9, h * 0.18)
    c.rect(x + w * 0.62, fy - h * 0.25, w * 0.1, h * 0.27)          # catenaccio
    for k in (0.1, 0.3, 0.85):
        c.circle(x + w * k, fy + h * 0.15, 3, fill=0)
    c.ellipse(x + w * 0.45, fy + h * 0.08, x + w * 0.5, fy + h * 0.22, fill=0)


def elettropistone(c, x, y, w, h):
    cy, r = y + h / 2, h * 0.2
    c.rect(x + w * 0.1, cy - r, w * 0.6, 2 * r)
    c.ellipse(x + w * 0.06, cy - r, x + w * 0.14, cy + r, fill=0)
    c.ellipse(x + w * 0.66, cy - r, x + w * 0.74, cy + r, fill=0)
    c.rect(x + w * 0.74, cy - r * 0.25, w * 0.24, r * 0.5)


def elettromaniglia(c, x, y, w, h):
    c.roundRect(x + w * 0.35, y, w * 0.25, h, 6)
    c.rect(x + w * 0.05, y + h * 0.62, w * 0.55, h * 0.12)
    c.circle(x + w * 0.475, y + h * 0.3, 5, fill=0)


def sensore(c, x, y, w, h):
    c.roundRect(x + w * 0.1, y + h * 0.35, w * 0.8, h * 0.3, 5)
    for k in (0.2, 0.8):
        c.circle(x + w * k, y + h * 0.5, 3, fill=0)


def lettore(c, x, y, w, h):
    c.roundRect(x + w * 0.2, y, w * 0.6, h, 6)
    for i in range(3):
        for j in range(4):
            c.rect(x + w * 0.28 + i * w * 0.15, y + h * 0.1 + j * h * 0.15, w * 0.1, h * 0.1)
    c.rect(x + w * 0.28, y + h * 0.72, w * 0.44, h * 0.18)


def semaforo(c, x, y, w, h):
    c.rect(x + w * 0.2, y, w * 0.6, h)
    c.setFillColor(colors.Color(0.8, 0.1, 0.1))
    c.circle(x + w * 0.5, y + h * 0.7, h * 0.13, fill=1)
    c.setFillColor(colors.Color(0.1, 0.6, 0.2))
    c.circle(x + w * 0.5, y + h * 0.3, h * 0.13, fill=1)
    c.setFillColor(colors.black)


def fusibile(c, x, y, w, h):
    cy = y + h / 2
    c.line(x + w * 0.05, cy, x + w * 0.25, cy)
    c.rect(x + w * 0.25, cy - h * 0.15, w * 0.45, h * 0.3)
    c.line(x + w * 0.25, cy, x + w * 0.7, cy)
    c.line(x + w * 0.7, cy, x + w * 0.9, cy)


def diodo(c, x, y, w, h):
    cy, s = y + h / 2, min(w, h) * 0.25
    xm = x + w * 0.45
    c.line(x + w * 0.05, cy, xm - s, cy)
    p = c.beginPath()
    p.moveTo(xm - s, cy + s)
    p.lineTo(xm - s, cy - s)
    p.lineTo(xm + s * 0.7, cy)
    p.close()
    c.drawPath(p, stroke=1, fill=1)
    c.line(xm + s * 0.7, cy - s, xm + s * 0.7, cy + s)
    c.line(xm + s * 0.7, cy, x + w * 0.9, cy)


def altro(c, x, y, w, h):
    c.rect(x, y, w, h)


DISEGNI = {"scheda": scheda, "alimentatore": alimentatore, "batteria": batteria, "rele": rele, "pulsante": pulsante,
           "serratura": serratura, "elettropistone": elettropistone, "elettromaniglia": elettromaniglia,
           "sensore": sensore, "lettore": lettore, "semaforo": semaforo, "fusibile": fusibile, "diodo": diodo,
           "altro": altro}


def tipo_da_testo(t: str) -> str:
    t = (t or "").lower()
    for chiave, tipo in (("fusibil", "fusibile"), ("diodo", "diodo"),
                         ("relè", "rele"), ("rele", "rele"), ("relay", "rele"), ("aliment", "alimentatore"),
                         ("batter", "batteria"), ("pulsant", "pulsante"), ("elettropist", "elettropistone"),
                         ("maniglia", "elettromaniglia"), ("serratur", "serratura"), ("lock", "serratura"),
                         ("sensor", "sensore"), ("lettor", "lettore"), ("tastier", "lettore"), ("semafor", "semaforo"),
                         ("consolle", "scheda"), ("centralin", "scheda"), ("circuit", "scheda"), ("scheda", "scheda"),
                         ("controller", "scheda")):
        if chiave in t:
            return tipo
    return "altro"


# posizione dei morsetti sui simboli (x, y relative al riquadro, y misurata dall'alto)
def _ruolo_rele(nome: str) -> str | None:
    n = nome.upper().replace(".", "").replace(" ", "")
    if n in ("A1", "BOBINA+", "+BOBINA", "B+", "BOB+") or "A1" in n:
        return "A1"
    if n in ("A2", "BOBINA-", "-BOBINA", "B-", "BOB-") or "A2" in n:
        return "A2"
    if n in ("NO", "NA") or n.startswith(("NO", "NA")):
        return "NA"
    if n.startswith("NC"):
        return "NC"
    if n.startswith(("COM", "C")):
        return "COM"
    return None


POS_RELE = {"A1": (0.22, 0.0), "A2": (0.22, 1.0), "NA": (0.52, 0.0), "NC": (0.84, 0.0), "COM": (0.68, 1.0)}


def ancore_simbolo(tipo: str, nomi: list[str]) -> dict[str, tuple[float, float]]:
    """Morsetti nei punti giusti del simbolo (relè, fusibile, diodo); gli altri restano senza posizione."""
    out = {}
    if tipo == "rele":
        for n in nomi:
            r = _ruolo_rele(n)
            if r:
                out[n] = POS_RELE[r]
    elif tipo in ("fusibile", "diodo"):
        sinistra = [n for n in nomi if n.upper().startswith(("IN", "A", "ANOD", "+", "1"))]
        for i, n in enumerate(nomi[:2]):
            lato_sx = n in sinistra if sinistra and len(sinistra) < len(nomi) else i == 0
            if tipo == "diodo" and n.upper().startswith(("K", "CATOD")):
                lato_sx = False
            out[n] = (0.05, 0.5) if lato_sx else (0.9, 0.5)
    return out
