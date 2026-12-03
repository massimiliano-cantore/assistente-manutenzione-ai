"""Pagina dello schema con i disegni veri dei prodotti (libreria ricavata dai vostri schemi .odg):
i fili arrivano sui morsetti disegnati, con percorsi ortogonali che girano attorno ai disegni.
Per i dispositivi senza disegno (es. relè aggiunto) si usa un simbolo con i morsetti sul bordo."""
from __future__ import annotations

from reportlab.lib import colors
from reportlab.lib.utils import ImageReader

from app.collegamenti.percorsi import Griglia
from app.collegamenti.simboli import DISEGNI, ancore_simbolo, tipo_da_testo

W, H = 842, 595
MARG_SX, MARG_DX, MARG_SU, MARG_GIU = 35, 35, 85, 120


def _colore(filo: str):
    from app.collegamenti.disegno import _colore as c
    return c(filo)


PICCOLI = ("fusibil", "diodo", "varistor", "resistenz", "condensator", "ponticell")


def _piccolo(d: dict) -> bool:
    t = f"{d.get('tipo', '')} {d.get('nome', '')}".lower()
    return not d.get("disegno") and any(p in t for p in PICCOLI)


def _righe(disp: list[dict]) -> list[list[dict]]:
    """Prodotti principali in alto (al massimo 4 per riga), componenti aggiunti sotto: come nei vostri schemi."""
    principali = [d for d in disp if not d.get("aggiunto")]
    aggiunti = [d for d in disp if d.get("aggiunto")]
    righe = [principali[i:i + 4] for i in range(0, len(principali), 4)]
    righe += [aggiunti[i:i + 6] for i in range(0, len(aggiunti), 6)]
    return [r for r in righe if r]


def impagina(c, schema: dict) -> None:
    disp = schema.get("dispositivi", [])
    for d in disp:
        dis = d.get("disegno")
        n = len(d.get("morsetti", []))
        if dis and dis.get("dim_cm"):
            d["_cm"] = tuple(dis["dim_cm"])
        elif "rel" in f"{d.get('tipo', '')} {d.get('nome', '')}".lower():
            d["_cm"] = (3.4, 3.2)
        elif _piccolo(d):
            d["_cm"] = (2.4, 1.0)
        else:
            d["_cm"] = (3.6, 1.6 + 0.4 * n)
    righe = _righe(disp)
    alt_disp, larg_disp = H - MARG_SU - MARG_GIU, W - MARG_SX - MARG_DX
    gap_x, gap_y, didascalia = 45, 30, 30
    # scala unica (proporzioni vere tra i disegni) che faccia stare tutte le righe nel foglio
    k = 28.0
    for r in righe:
        k = min(k, (larg_disp - gap_x * (len(r) - 1)) / sum(d["_cm"][0] for d in r))
    tot_h = sum(max(d["_cm"][1] for d in r) for r in righe)
    k = min(k, (alt_disp - (gap_y + didascalia) * len(righe)) / tot_h)
    k = max(k, 6)
    griglia = Griglia(W, H, 6)
    griglia.blocca(0, 0, W, 50, margine=0)                    # titolo
    griglia.blocca(0, H - MARG_GIU + 20, W, H, margine=0)     # leggenda
    griglia.blocca(0, 0, 8, H, margine=0)
    griglia.blocca(W - 8, 0, W, H, margine=0)
    morsetti: dict[str, tuple[float, float, tuple]] = {}      # "ID:nome" -> (x, y, riquadro), y misurata da sopra
    y = MARG_SU
    for r in righe:
        dims = [(max(d["_cm"][0] * k, 55 if _piccolo(d) else 70), max(d["_cm"][1] * k, 40)) for d in r]
        spazio = (larg_disp - sum(w for w, _ in dims)) / (len(r) + 1)
        x = MARG_SX + spazio
        alto_riga = max(h for _, h in dims)
        for d, (w, h) in zip(r, dims, strict=True):
            xx, yy = x, y + (alto_riga - h) / 2
            riq = (xx, yy, xx + w, yy + h)
            griglia.blocca(*riq, margine=1)
            dis = d.get("disegno")
            liberi = []
            if dis:
                c.drawImage(ImageReader(dis["file"]), xx, H - yy - h, w, h, mask="auto", preserveAspectRatio=False)
                mappa, ancore = dis.get("mappa", {}), dis.get("ancore", [])
                for m in d.get("morsetti", []):
                    i = mappa.get(m["nome"])
                    if i is not None and i < len(ancore):
                        morsetti[f"{d['id']}:{m['nome']}"] = (xx + ancore[i][0] * w, yy + ancore[i][1] * h, riq)
                    else:
                        liberi.append(m)
            else:
                tipo = tipo_da_testo(f"{d.get('nome', '')} {d.get('specifiche', '')}")
                tipo = tipo if tipo != "altro" else (d.get("tipo") or "altro")
                c.setStrokeColor(colors.black)
                DISEGNI.get(tipo, DISEGNI["altro"])(c, xx, H - yy - h, w, h)
                pos_s = ancore_simbolo(tipo, [m["nome"] for m in d.get("morsetti", [])])
                liberi = []
                for m in d.get("morsetti", []):
                    if m["nome"] in pos_s:
                        rx, ry = pos_s[m["nome"]]
                        px, py = xx + rx * w, yy + ry * h
                        morsetti[f"{d['id']}:{m['nome']}"] = (px, py, riq)
                        c.setFont("Helvetica", 5.5)
                        c.drawString(px + 2, H - py + (2 if ry == 0 else -7), m["nome"][:8])
                    else:
                        liberi.append(m)
            # morsetti senza posizione sul disegno: sul bordo destro, uno sotto l'altro, con la sigla
            passo = min(14, h / max(len(liberi), 1))
            for j, m in enumerate(liberi):
                px, py = xx + w, yy + passo * (j + 0.5)
                c.setStrokeColor(colors.black)
                c.setFillColor(colors.white)
                c.circle(px, H - py, 3.5, fill=1)
                c.setFillColor(colors.red if dis else colors.black)
                c.setFont("Helvetica-Oblique" if dis else "Helvetica", 5.5)
                c.drawRightString(px - 5, H - py - 2, (m["nome"] + ("?" if dis else ""))[:22])
                morsetti[f"{d['id']}:{m['nome']}"] = (px, py, riq)
            c.setFillColor(colors.black)
            c.setFont("Helvetica-Bold", 7.5)
            c.drawCentredString(xx + w / 2, H - (yy + h + 10), _accorcia(f"{d['id']} - {d.get('nome', '')}",
                                                                        "Helvetica-Bold", 7.5, w + spazio - 6))
            c.setFont("Helvetica", 7)
            sotto = " ".join(t for t in (f"Art. {d['codice']}" if d.get("codice") else "",
                                         d.get("specifiche", "") if d.get("aggiunto") else "") if t)
            if sotto:
                c.drawCentredString(xx + w / 2, H - (yy + h + 19), _accorcia(sotto, "Helvetica", 7, w + spazio - 6))
            griglia.blocca(xx, yy + h, xx + w, yy + h + 22, margine=0)
            x += w + spazio
        y += alto_riga + gap_y + didascalia
    # fili, raggruppati per nodo elettrico (morsetti collegati tra loro direttamente o attraverso altri fili)
    capo: dict[str, str] = {}

    def radice(k):
        while capo.setdefault(k, k) != k:
            k = capo[k]
        return k
    validi = [(n, col) for n, col in enumerate(schema.get("collegamenti", []), 1)
              if col.get("da") in morsetti and col.get("a") in morsetti]
    for _, col in validi:
        capo[radice(col["da"])] = radice(col["a"])

    def uscita(chiave):
        px, py, (x0, y0, x1, y1) = morsetti[chiave]
        dist = {"sx": px - x0, "dx": x1 - px, "su": py - y0, "giu": y1 - py}
        lato = min(dist, key=dist.get)
        passo = {"sx": (-6, 0), "dx": (6, 0), "su": (0, -6), "giu": (0, 6)}[lato]
        q = {"sx": (x0 - 18, py), "dx": (x1 + 18, py), "su": (px, y0 - 18), "giu": (px, y1 + 18)}[lato]
        for _ in range(15):
            if griglia.cella(*q) not in griglia.ostacoli:
                break
            q = (q[0] + passo[0], q[1] + passo[1])
        return (px, py), q

    # prima i nodi con più fili, e dentro ogni nodo prima i fili più corti
    def lunghezza(col):
        (ax, ay, _), (bx, by, _) = morsetti[col["da"]], morsetti[col["a"]]
        return abs(ax - bx) + abs(ay - by)
    nodi: dict[str, list] = {}
    for n, col in validi:
        nodi.setdefault(radice(col["da"]), []).append((n, col))
    ordine = sorted(nodi.items(), key=lambda kv: -len(kv[1]))
    usati: dict[str, int] = {}
    gruppo: dict[str, str] = {}                 # morsetti già uniti da fili disegnati

    def g(k):
        while gruppo.setdefault(k, k) != k:
            k = gruppo[k]
        return k
    celle_gruppo: dict[str, set] = {}
    for nodo, fili in ordine:
        collegati: set[str] = set()
        for n, col in sorted(fili, key=lambda t: lunghezza(t[1])):
            a, b = col["da"], col["a"]
            if a in collegati and b not in collegati:
                a, b = b, a
            if a in collegati and b in collegati and g(a) == g(b):
                continue                               # già collegati elettricamente nel disegno
            (pa, qa) = uscita(a)
            celle = celle_gruppo.get(g(b), set()) if b in collegati else set()
            if celle:
                arrivi, fine = celle, None             # ci si attacca al tratto già disegnato: giunzione
            else:
                fine = uscita(b)
                arrivi = {griglia.cella(*fine[1])}
            tratto = griglia.percorso(qa, arrivi, nodo)
            punti = [pa] + tratto + ([fine[1], fine[0]] if fine else [])
            pulito = [punti[0]]
            for q in punti[1:]:
                if abs(q[0] - pulito[-1][0]) > .01 or abs(q[1] - pulito[-1][1]) > .01:
                    pulito.append(q)
            c.setStrokeColor(_colore(col.get("filo", "")))
            c.setLineWidth(1.3)
            c.setDash(2, 2) if not col.get("verificato", True) else c.setDash()
            p = c.beginPath()
            p.moveTo(pulito[0][0], H - pulito[0][1])
            for q in pulito[1:]:
                p.lineTo(q[0], H - q[1])
            c.drawPath(p, stroke=1, fill=0)
            c.setDash()
            c.setFillColor(colors.black)
            if fine is None:                           # pallino di giunzione sul tratto esistente
                c.circle(pulito[-1][0], H - pulito[-1][1], 2.6, fill=1)
            for estremo in (a, b) if fine else (a,):
                usati[estremo] = usati.get(estremo, 0) + 1
                c.circle(morsetti[estremo][0], H - morsetti[estremo][1], 1.8, fill=1)
            collegati.update({a, b})
            nuove = {griglia.cella(*q) for q in griglia_celle(pulito, griglia)}
            unione = celle_gruppo.pop(g(a), set()) | celle_gruppo.pop(g(b), set()) | nuove
            gruppo[g(a)] = g(b)
            celle_gruppo[g(b)] = unione
            if len(pulito) > 1:
                seg = max(zip(pulito, pulito[1:], strict=False),
                          key=lambda s: abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1]))
                mx, my = (seg[0][0] + seg[1][0]) / 2, (seg[0][1] + seg[1][1]) / 2
                c.setFont("Helvetica", 6)
                c.drawString(mx + 2, H - my + 2, str(n))


def griglia_celle(punti, griglia):
    """Tutti i punti (a passo di griglia) lungo una spezzata ortogonale."""
    out = []
    for (x0, y0), (x1, y1) in zip(punti, punti[1:], strict=False):
        n = int(max(abs(x1 - x0), abs(y1 - y0)) // griglia.passo) + 1
        out += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n + 1)]
    return out


def _accorcia(t: str, font: str, dim: float, larg: float) -> str:
    """Taglia il testo a parola intera perché stia nella larghezza (con … se tagliato)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    t = " ".join(str(t).split())
    if stringWidth(t, font, dim) <= larg:
        return t
    parole = t.split()
    while len(parole) > 1 and stringWidth(" ".join(parole) + "…", font, dim) > larg:
        parole.pop()
    return " ".join(parole).rstrip(",;:(-") + "…"
