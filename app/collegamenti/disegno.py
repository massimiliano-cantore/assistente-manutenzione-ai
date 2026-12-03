"""Disegno dello schema di collegamento in PDF, nello stile degli schemi di connessione l'azienda:
dispositivi disegnati (o immagine vera del prodotto), morsetti numerati nei cerchietti con la sigla,
fili ortogonali con pallini di giunzione, componenti aggiunti (relè tratteggiato...), leggenda.
Seconda pagina: tabella dei collegamenti, controlli, note, fonti. Scritta BOZZA finché non è approvato."""
from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.collegamenti.simboli import DISEGNI, tipo_da_testo

COLORI = {"rosso": colors.red, "nero": colors.black, "blu": colors.blue, "marrone": colors.brown,
          "verde": colors.green, "giallo": colors.Color(0.85, 0.7, 0), "bianco": colors.grey,
          "grigio": colors.darkgrey, "arancio": colors.Color(1, 0.45, 0), "viola": colors.purple,
          "rosa": colors.pink, "azzurro": colors.Color(0.2, 0.6, 0.9)}
PASSO_MORSETTI = 17


def _colore(filo: str):
    f = (filo or "").lower()
    return next((c for nome, c in COLORI.items() if nome in f), colors.Color(0.2, 0.2, 0.2))


def _bozza(c, w, h, stato):
    c.saveState()
    c.setFillColor(colors.Color(1, 0, 0, alpha=0.07))
    c.setFont("Helvetica-Bold", 80)
    c.translate(w / 2, h / 2)
    c.rotate(25)
    c.drawCentredString(0, 0, "BOZZA")
    c.restoreState()
    c.setFillColor(colors.red)
    c.setFont("Helvetica-Bold", 9)
    c.drawRightString(w - 20, h - 16, stato)
    c.setFillColor(colors.black)


def _immagine(d: dict, cartella_img: Path | None):
    if not cartella_img or not d.get("immagine"):
        return None
    f = Path(d["immagine"])
    f = f if f.is_absolute() else cartella_img / f
    return ImageReader(str(f)) if f.exists() else None


def _disegna_dispositivo(c, d: dict, x: float, y: float, w: float, lato: str, cartella_img) -> dict:
    """Disegna un dispositivo con la sua morsettiera; restituisce {nome morsetto: (x, y)} e l'ingombro.
    lato = dove sta la morsettiera ('destra' o 'sinistra'), verso il centro del foglio."""
    morsetti = d.get("morsetti", [])
    alt_mors = max(len(morsetti), 1) * PASSO_MORSETTI + 8
    w_dis = w - 34 - 62                     # spazio per morsettiera e sigle dei morsetti
    h_dis = max(70, min(150, alt_mors))
    alto = max(h_dis, alt_mors)
    x_dis = x + (0 if lato == "destra" else 34 + 62)
    y_dis = y - alto + (alto - h_dis) / 2
    img = _immagine(d, cartella_img)
    tipo = d.get("tipo") or tipo_da_testo(f"{d.get('nome', '')} {d.get('specifiche', '')}")
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.8)
    if img is not None:
        iw, ih = img.getSize()
        s = min(w_dis / iw, h_dis / ih)
        c.drawImage(img, x_dis + (w_dis - iw * s) / 2, y_dis + (h_dis - ih * s) / 2, iw * s, ih * s, mask="auto")
    else:
        DISEGNI.get(tipo, DISEGNI["altro"])(c, x_dis, y_dis, w_dis, h_dis)
    # morsettiera: cerchietti numerati, sigla accanto
    xm = x + w - 12 if lato == "destra" else x + 12
    c.setStrokeColor(colors.black)
    if morsetti:
        c.rect(xm - 9, y - alt_mors + 4, 18, alt_mors - 4)
    pos = {}
    for k, m in enumerate(morsetti):
        yy = y - 12 - k * PASSO_MORSETTI
        c.setFillColor(colors.white)
        c.circle(xm, yy, 6.5, fill=1)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 7)
        c.drawCentredString(xm, yy - 2.5, str(k + 1))
        c.setFont("Helvetica-Bold", 7)
        etichetta = m["nome"] + (f" {m['tensione']}" if m.get("tensione") else "")
        if lato == "destra":
            c.drawRightString(xm - 11, yy - 2.5, etichetta[:16])
            pos[m["nome"]] = (xm + 6.5, yy, 1)
        else:
            c.drawString(xm + 11, yy - 2.5, etichetta[:16])
            pos[m["nome"]] = (xm - 6.5, yy, -1)
    # nome sotto, come negli schemi l'azienda
    c.setFont("Helvetica", 8.5)
    righe = [d.get("nome", "")]
    if d.get("produttore") or d.get("codice"):
        righe.append(" ".join(t for t in (d.get("produttore", ""), f"Art. {d['codice']}" if d.get("codice") else "")
                              if t))
    if d.get("aggiunto") and d.get("specifiche"):
        righe.append(d["specifiche"])
    for i, r in enumerate(righe):
        c.drawCentredString(x + w / 2, y - alto - 11 - i * 10, r[:48])
    basso = y - alto - 14 - len(righe) * 10
    return {"pos": {k: (*v, basso) for k, v in pos.items()}, "basso": basso}


def pagina_schema(schema: dict, file: Path, cartella_img: Path | None = None, odg: bool = False) -> None:
    w, h = landscape(A4)
    if odg:
        from app.collegamenti.odg import TelaODG
        c = TelaODG(file, pagesize=(w, h))
    else:
        c = canvas.Canvas(str(file), pagesize=(w, h))
    if schema.get("approvato"):
        c.setFillColor(colors.Color(0, 0.45, 0))
        c.setFont("Helvetica-Bold", 9)
        c.drawRightString(w - 20, h - 16, schema.get("stato", ""))
        c.setFillColor(colors.black)
    else:
        _bozza(c, w, h, schema.get("stato", ""))
    from reportlab.pdfbase.pdfmetrics import stringWidth
    titolo = " ".join(schema.get("titolo", "Schema di collegamento").upper().split())
    dim = 12.0
    while dim > 7 and stringWidth(titolo, "Helvetica-Bold", dim) > w - 230:
        dim -= 0.5
    c.setFont("Helvetica-Bold", dim)
    if stringWidth(titolo, "Helvetica-Bold", dim) > w - 230:        # ancora troppo lungo: due righe
        parole, riga1 = titolo.split(), ""
        while parole and stringWidth(riga1 + " " + parole[0], "Helvetica-Bold", dim) <= w - 230:
            riga1 = (riga1 + " " + parole.pop(0)).strip()
        c.drawCentredString(w / 2, h - 26, riga1)
        c.drawCentredString(w / 2, h - 26 - dim - 1, " ".join(parole)[:140])
    else:
        c.drawCentredString(w / 2, h - 30, titolo)
    if any(d.get("disegno") for d in schema.get("dispositivi", [])):     # disegni veri dalla libreria
        from app.collegamenti.impagina import impagina
        impagina(c, schema)
        _leggenda(c, schema, w)
        c.showPage()
        c.save()
        return
    disp = schema.get("dispositivi", [])
    sinistra = [d for d in disp if d["id"] == "A"]
    destra = [d for d in disp if d["id"] == "B"]
    mezzo = [d for d in disp if d["id"] not in ("A", "B")]
    pos: dict[str, tuple] = {}          # "ID:morsetto" -> (x, y, direzione d'uscita ±1, fondo del dispositivo)
    fondo = h
    larghezza = 215
    for i, (gruppo, x, lato) in enumerate(((sinistra, 30, "destra"), (mezzo, w / 2 - 95, "sinistra"),
                                           (destra, w - 30 - larghezza, "sinistra"))):
        y = h - 60
        for d in gruppo:
            larg = 190 if i == 1 else larghezza
            r = _disegna_dispositivo(c, d, x, y, larg, lato, cartella_img)
            for nome, p in r["pos"].items():
                pos[f"{d['id']}:{nome}"] = p
            y = r["basso"] - 18
            fondo = min(fondo, y)
    # fili: si esce dal morsetto verso l'esterno della morsettiera; se i due morsetti si guardano il filo
    # va dritto con un gradino, altrimenti gira sotto i dispositivi (mai sopra un disegno)
    uso: dict[str, int] = {}
    n_bus = 0
    for n, col in enumerate(schema.get("collegamenti", [])):
        a, b = col.get("da"), col.get("a")
        if a not in pos or b not in pos:
            continue
        (xa, ya, da, fa), (xb, yb, db, fb) = pos[a], pos[b]
        if (xa > xb) or (xa == xb and ya < yb):
            (xa, ya, da, fa), (xb, yb, db, fb) = (xb, yb, db, fb), (xa, ya, da, fa)
        corsia = ((n % 9) - 4) * 5
        uscita_a = xa + da * (14 + abs(corsia))
        uscita_b = xb + db * (14 + abs(corsia))
        c.setStrokeColor(_colore(col.get("filo", "")))
        c.setLineWidth(1.4)
        c.setDash(2, 2) if not col.get("verificato", True) else c.setDash()
        if da > 0 and db < 0 and uscita_a < uscita_b:            # si guardano: percorso diretto
            xm = (xa + xb) / 2 + corsia
            punti = [(xa, ya), (xm, ya), (xm, yb), (xb, yb)]
        else:                                                  # giro sotto i dispositivi
            n_bus += 1
            ybus = min(fa, fb) - 6 - n_bus * 6
            punti = [(xa, ya), (uscita_a, ya), (uscita_a, ybus), (uscita_b, ybus), (uscita_b, yb), (xb, yb)]
            fondo = min(fondo, ybus - 10)
        p = c.beginPath()
        p.moveTo(*punti[0])
        for q in punti[1:]:
            p.lineTo(*q)
        c.drawPath(p, stroke=1, fill=0)
        c.setDash()
        c.setFillColor(colors.black)
        for estremo in (a, b):                      # pallino di giunzione se più fili sullo stesso morsetto
            uso[estremo] = uso.get(estremo, 0) + 1
            if uso[estremo] > 1:
                c.circle(pos[estremo][0], pos[estremo][1], 2.6, fill=1)
        c.setFont("Helvetica", 6.5)
        c.drawString(punti[1][0] + 2, punti[1][1] + 2, str(n + 1))
    # leggenda in basso a sinistra
    righe = ["Leggenda"]
    for d in mezzo:
        righe.append(f"{d['id']} = {d.get('nome', '')}" + (f" ({d['specifiche']})" if d.get("specifiche") else ""))
    righe += [f"- {x}" for x in schema.get("note", [])[:5]]
    righe.append("Tratteggio = collegamento da verificare. I numeri sui fili rimandano alla tabella.")
    c.setFillColor(colors.black)
    yy = min(fondo - 10, 150)
    for i, r in enumerate(righe):
        c.setFont("Helvetica-Bold" if i == 0 else "Helvetica", 8)
        for k in range(0, len(r), 95):
            c.drawString(40, yy, r[k:k + 95])
            yy -= 10
        if yy < 25:
            break
    c.setFont("Helvetica", 7)
    c.drawRightString(w - 20, 14, _piede(schema))
    c.showPage()
    c.save()


def _piede(schema: dict) -> str:
    if schema.get("approvato"):
        a = schema["approvato"]
        return f"Generato il {schema.get('generato', '')} - approvato da {a.get('da', '')} il {a.get('il', '')}"
    return f"Generato il {schema.get('generato', '')} - bozza da verificare prima dell'uso"


def _leggenda(c, schema: dict, w: float) -> None:
    righe = ["Leggenda"]
    for d in schema.get("dispositivi", []):
        if d.get("aggiunto"):
            righe.append(f"{d['id']} = {d.get('nome', '')}" + (f" ({d['specifiche']})" if d.get("specifiche") else ""))
    righe += [f"- {x}" for x in schema.get("note", [])[:4]]
    righe.append("Tratteggio = collegamento da verificare. In rosso con '?' i morsetti non trovati sul disegno.")
    yy = 100
    for i, r in enumerate(righe):
        c.setFont("Helvetica-Bold" if i == 0 else "Helvetica", 7.5)
        for k in range(0, len(r), 110):
            c.drawString(30, yy, r[k:k + 110])
            yy -= 9
        if yy < 18:
            break
    c.setFont("Helvetica", 7)
    c.drawRightString(w - 20, 12, _piede(schema))


def pagine_tabella(schema: dict, file: Path) -> None:
    st = getSampleStyleSheet()
    p = lambda t: Paragraph(str(t), st["BodyText"])  # noqa: E731
    doc = SimpleDocTemplate(str(file), pagesize=landscape(A4), leftMargin=20, rightMargin=20, topMargin=20,
                            bottomMargin=20)
    el = [Paragraph(f"{schema.get('titolo', '')} - {schema.get('stato', '')}", st["Heading2"])]
    righe = [["#", "Da", "A", "Segnale", "Filo", "Fonte", "Verificato"]]
    for n, c in enumerate(schema.get("collegamenti", []), 1):
        righe.append([n, p(c.get("da", "")), p(c.get("a", "")), p(c.get("segnale", "")), p(c.get("filo", "")),
                      p(c.get("fonte", "")), "sì" if c.get("verificato", True) else "NO"])
    t = Table(righe, colWidths=[20, 120, 120, 150, 90, 230, 50], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 7),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.9, 0.92, 0.96)),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    el.append(t)
    aggiunti = [d for d in schema.get("dispositivi", []) if d.get("aggiunto")]
    if aggiunti:
        el += [Spacer(1, 8), Paragraph("Componenti aggiunti", st["Heading3"])]
        el += [p(f"<b>{d['id']} {d.get('nome', '')}</b>: {d.get('specifiche', '')}") for d in aggiunti]
    for titolo, chiave in (("Controlli automatici", "controlli"), ("Note per l'installatore", "note")):
        if schema.get(chiave):
            el += [Spacer(1, 8), Paragraph(titolo, st["Heading3"])] + [p("• " + x) for x in schema[chiave]]
    if schema.get("fonti"):
        el += [Spacer(1, 8), Paragraph("Fonti", st["Heading3"])]
        el += [p(f"• {f.get('titolo', '')} <font color='blue'>{f.get('url', '')}</font>") for f in schema["fonti"]]
    doc.build(el)


def disegna(schema: dict, file: Path, cartella_img: Path | None = None) -> None:
    """PDF finale: pagina dello schema + pagine con tabella, componenti aggiunti, controlli, note e fonti."""
    from pypdf import PdfReader, PdfWriter
    p1, p2 = file.with_suffix(".p1.pdf"), file.with_suffix(".p2.pdf")
    pagina_schema(schema, p1, cartella_img)
    pagine_tabella(schema, p2)
    w = PdfWriter()
    for f in (p1, p2):
        for pg in PdfReader(str(f)).pages:
            w.add_page(pg)
    with open(file, "wb") as fo:
        w.write(fo)
    p1.unlink()
    p2.unlink()
    try:                                            # versione modificabile in LibreOffice Draw
        pagina_schema(schema, file.with_suffix(".odg"), cartella_img, odg=True)
    except Exception:  # noqa: BLE001 - il PDF resta comunque valido
        pass
