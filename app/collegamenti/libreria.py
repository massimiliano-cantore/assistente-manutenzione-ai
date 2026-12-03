"""Libreria dei disegni dei prodotti, ricavata dagli schemi di connessione in LibreOffice Draw (.odg).

Negli ODG i prodotti sono immagini inserite nel disegno e i fili sono linee che arrivano su punti precisi di
quelle immagini: da qui si ricavano, per ogni disegno (deduplicato), i codici articolo (dalle scritte vicine),
il nome, la dimensione reale in cm e le "ancore" = punti dove arrivano i fili, cioè i morsetti.

    python -m scripts.crea_libreria_disegni CARTELLA_SCHEMI [ALTRE...] DATI_AZIENDA

Tutto va in <DatiAzienda>/collegamenti/libreria/ (libreria.json + img/), mai nel repository.
"""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

D = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"
S = "{urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0}"
X = "{http://www.w3.org/1999/xlink}"
COD = re.compile(r"(?:art(?:icolo)?\.?|item|cod\.?)\s*[:.]?\s*(OP)?\s*(\d{4,7}[A-Z]{0,3})", re.I)
NUDO = re.compile(r"\b(\d{5,7}[A-Z]?)\b")
PAROLE = ("alimentator", "batteri", "elettropist", "serratur", "elettroserr", "scheda", "consolle", "semafor",
          "sensor", "tastier", "lettor", "pulsant", "relè", "rele", "magnet", "incontro", "maniglia", "cilindr",
          "trasformator", "interfaccia", "centralin", "selettor", "spia", "sirena", "citofon")


def _cm(v):
    m = re.match(r"(-?[\d.]+)(cm|mm|in|pt)?", v or "")
    return float(m[1]) * {"cm": 1, "mm": .1, "in": 2.54, "pt": 2.54 / 72}[m[2] or "cm"] if m else None


def _testo(el) -> str:
    return " ".join(t.strip() for t in el.itertext() if t.strip())


def _ruotata(z, href, pic, tr, w, h, cartella_img):
    """Immagine con draw:transform="rotate (a) translate (x y)": se l'angolo è un multiplo di 90 gradi si salva
    la copia girata e si restituisce come se non fosse ruotata (hash, x, y, larghezza, altezza)."""
    import math
    m = re.search(r"rotate\s*\(\s*(-?[\d.]+)\s*\)\s*translate\s*\(\s*(\S+)\s+(\S+?)\s*\)", tr)
    if not m:
        return None
    a = float(m[1]) % (2 * math.pi)
    tx, ty = _cm(m[2]), _cm(m[3])
    quarti = round(a / (math.pi / 2)) % 4
    if abs(a - quarti * math.pi / 2) > 0.05 and abs(a - 2 * math.pi) > 0.05 or tx is None or ty is None:
        return None
    # ODF: x' = u cos a + v sin a + tx ; y' = -u sin a + v cos a + ty (rotazione antioraria a video)
    box = {0: (tx, ty, w, h), 1: (tx, ty - w, h, w), 2: (tx - w, ty - h, w, h), 3: (tx - h, ty, h, w)}[quarti]
    if quarti == 0:
        return (pic[href], *box)
    nome = f"{pic[href]}r{quarti * 90}"
    dest = cartella_img / f"{nome}.png"
    if not dest.exists():
        try:
            import io

            from PIL import Image
            Image.open(io.BytesIO(z.read(href))).rotate(quarti * 90, expand=True).save(dest)
        except Exception:  # noqa: BLE001
            return None
    return (nome, *box)


def leggi_odg(f: Path, cartella_img: Path, raccolta: dict) -> None:
    z = zipfile.ZipFile(f)
    root = ET.fromstring(z.read("content.xml"))
    pic = {}
    for n in z.namelist():
        if n.startswith("Pictures/") and not n.endswith("/"):
            b = z.read(n)
            h = hashlib.sha1(b).hexdigest()[:12]
            pic[n] = h
            dest = cartella_img / f"{h}.{n.rsplit('.', 1)[-1].lower()}"
            if not dest.exists():
                dest.write_bytes(b)
    immagini, linee, testi = [], [], []
    for el in root.iter():
        if el.tag == D + "frame":
            x, y, w, h = (_cm(el.get(S + k)) for k in ("x", "y", "width", "height"))
            img = el.find(D + "image")
            if img is not None and img.get(X + "href") in pic and None not in (w, h):
                tr = el.get(D + "transform")
                if not tr and None not in (x, y):
                    immagini.append((pic[img.get(X + "href")], x, y, w, h))
                elif tr:                          # disegni ruotati di 90/180 gradi (es. centraline girate)
                    r = _ruotata(z, img.get(X + "href"), pic, tr, w, h, cartella_img)
                    if r:
                        immagini.append(r)
                        x, y = r[1], r[2]
            t = _testo(el)
            if t and x is not None:
                testi.append((t, x, y, w or 0, h or 0))
        elif el.tag in (D + "line", D + "connector"):
            p = [_cm(el.get(S + k)) for k in ("x1", "y1", "x2", "y2")]
            if None not in p:
                linee.append(p)
        elif el.tag == D + "custom-shape":
            t = _testo(el)
            x, y, w, h = (_cm(el.get(S + k)) for k in ("x", "y", "width", "height"))
            if t and x is not None:
                testi.append((t, x, y, w or 0, h or 0))
    didascalie: dict[int, str] = {}
    for i, (h_, x, y, w, h) in enumerate(immagini):
        e = raccolta[h_]
        e["usi"] += 1
        e["file"].add(f.name)
        e["dim"] = (round(w, 2), round(h, 2))
        for x1, y1, x2, y2 in linee:
            for px, py in ((x1, y1), (x2, y2)):
                if x - .1 <= px <= x + w + .1 and y - .1 <= py <= y + h + .1:
                    e["ancore"].append((round((px - x) / w, 3), round((py - y) / h, 3)))
        # la didascalia è la scritta con codice o nome di prodotto più vicina al disegno (non quelle dei vicini)
        vicine = []
        for t, tx, ty, tw, th in testi:
            if not (COD.search(t) or NUDO.search(t) or any(p in t.lower() for p in PAROLE)):
                continue
            cx, cy = tx + tw / 2, ty + th / 2
            dx = max(x - cx, 0, cx - (x + w))
            dy = max(y - cy, 0, cy - (y + h))
            dist = (dx * dx + dy * dy) ** .5
            if dist <= 2.5:
                vicine.append((dist, t[:120]))
        e["testi"] += [t for _, t in sorted(vicine)[:1]]
        if vicine:
            didascalie[i] = sorted(vicine)[0][1]
    # disegni senza scritta (es. la centralina della tastiera 77301, collegata col "cavo tastiera"): sono parte
    # del prodotto con didascalia più vicino; servono quando quel disegno non ha morsetti
    for i, (h_, x, y, w, h) in enumerate(immagini):
        if i in didascalie:
            continue
        vicini = []
        for j, (_, x2, y2, w2, h2) in enumerate(immagini):
            if j in didascalie:
                dx = max(x2 - (x + w), x - (x2 + w2), 0)
                dy = max(y2 - (y + h), y - (y2 + h2), 0)
                if (dx * dx + dy * dy) ** .5 <= 4:
                    vicini.append(((dx * dx + dy * dy) ** .5, didascalie[j]))
        if vicini:
            raccolta[h_]["testi_parte"].append(min(vicini)[1])


def centra_sui_morsetti(file_img: Path, ancore: list[list[float]]) -> list[list[float]]:
    """I fili negli schemi finiscono vicino al morsetto, non sempre al centro: si sposta ogni punto sul centro
    del cerchietto (vite del morsetto) più vicino, se nel disegno ce n'è uno a pochi pixel.
    Si calcola una mappa "quanto qui c'è un anello scuro con il centro chiaro" con una convoluzione per
    alcuni raggi, poi per ogni punto si cerca il massimo nei dintorni."""
    try:
        import numpy as np
        from PIL import Image
        from scipy.ndimage import correlate
        im = Image.open(file_img).convert("L")
    except Exception:  # noqa: BLE001
        return ancore
    s = 400 / max(im.size) if max(im.size) > 400 else 1.0       # immagini grandi: si lavora ridotti
    if s != 1.0:
        im = im.resize((int(im.width * s), int(im.height * s)))
    a = (np.asarray(im) < 150).astype(float)
    hh, ww = a.shape
    mappa = np.full(a.shape, -1.0)
    for r in range(3, 10):
        yy, xx = np.mgrid[-r - 1:r + 2, -r - 1:r + 2]
        d = np.hypot(xx, yy)
        anello = (np.abs(d - r) < 0.6).astype(float)
        dentro = (d < r * 0.55).astype(float)
        k = anello / anello.sum() - dentro / max(dentro.sum(), 1)
        mappa = np.maximum(mappa, correlate(a, k, mode="constant"))
    out = []
    win = max(4, int(0.04 * max(ww, hh)))
    for x, y, *resto in ancore:
        cx0, cy0 = int(x * ww), int(y * hh)
        y0, y1, x0, x1 = max(cy0 - win, 0), min(cy0 + win + 1, hh), max(cx0 - win, 0), min(cx0 + win + 1, ww)
        if y1 <= y0 or x1 <= x0:
            out.append([x, y, *resto])
            continue
        zona = mappa[y0:y1, x0:x1]
        j, i = np.unravel_index(np.argmax(zona), zona.shape)
        if zona[j, i] > 0.6:
            out.append([round((x0 + i) / ww, 4), round((y0 + j) / hh, 4), *resto])
        else:
            out.append([x, y, *resto])
    return out


def costruisci(cartelle: list[Path], dest: Path) -> dict:
    img = dest / "img"
    img.mkdir(parents=True, exist_ok=True)
    raccolta = defaultdict(lambda: {"usi": 0, "file": set(), "ancore": [], "testi": [], "testi_parte": [],
                                     "dim": None})
    letti = 0
    for c in cartelle:
        for f in Path(c).rglob("*"):
            if f.suffix.lower() == ".odg":
                try:
                    leggi_odg(f, img, raccolta)
                    letti += 1
                except Exception:  # noqa: BLE001, S112 - file rovinato: si salta
                    continue
    out = {}
    for h, v in raccolta.items():
        cod = Counter()
        parte = not v["testi"] and bool(v["testi_parte"])
        for t in v["testi"] or v["testi_parte"]:
            for m in COD.finditer(t):
                cod[(m[1] or "") + m[2]] += 3
            for m in NUDO.finditer(t):
                cod[m[1]] += 1
        nomi = Counter(t for t in v["testi"] or v["testi_parte"] if any(p in t.lower() for p in PAROLE) and len(t) < 70)
        gruppi: list[list[float]] = []          # [x medio, y medio, quanti fili, somma x, somma y]
        for x, y in v["ancore"]:
            for g in gruppi:
                if abs(g[0] - x) < .02 and abs(g[1] - y) < .02:
                    g[2] += 1
                    g[3] += x
                    g[4] += y
                    g[0], g[1] = g[3] / g[2], g[4] / g[2]
                    break
            else:
                gruppi.append([x, y, 1, x, y])
        gruppi = [[round(g[0], 4), round(g[1], 4), g[2]] for g in gruppi]
        file_img = next((p.name for p in img.glob(f"{h}.*")), "")
        if file_img and gruppi:
            gruppi = centra_sui_morsetti(img / file_img, sorted(gruppi, key=lambda g: -g[2])[:60])
        out[h] = {"codici": [c for c, _ in cod.most_common(4)], "nome": nomi.most_common(1)[0][0] if nomi else "",
                  "parte": parte,
                  "usi": v["usi"], "dim_cm": v["dim"], "immagine": file_img,
                  "ancore": sorted([g for g in gruppi if -.05 <= g[0] <= 1.05 and -.05 <= g[1] <= 1.05],
                                   key=lambda g: -g[2])[:60],
                  "esempi": sorted(v["file"])[:5]}
    (dest / "libreria.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"schemi_letti": letti, "disegni": len(out), "con_codice": sum(1 for o in out.values() if o["codici"]),
            "con_morsetti": sum(1 for o in out.values() if o["ancore"])}


class Libreria:
    def __init__(self, cartella: Path):
        self.cartella = Path(cartella)
        f = self.cartella / "libreria.json"
        self.voci: dict = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        self._per_codice: dict[str, list[tuple[int, str]]] = {}
        for h, v in self.voci.items():
            for i, c in enumerate(v["codici"]):
                self._per_codice.setdefault(c.upper(), []).append((i, h))

    def _migliore(self, cand: list[tuple[int, str]], nome: str = "") -> str | None:
        """Prima i disegni dove il codice è quello principale e il nome somiglia (alimentatore, semaforo...),
        poi quelli con i punti dei morsetti noti e i più usati."""
        parole = [w[:6] for w in re.findall(r"[a-zà-ù]{4,}", nome.lower())]

        def punteggio(t):
            v = self.voci[t[1]]
            simile = sum(w in v["nome"].lower() for w in parole)
            return (-t[0], simile, min(len(v["ancore"]), 4), v["usi"])
        return max(cand, key=punteggio, default=(0, None))[1]

    def trova(self, codice: str = "", nome: str = "") -> dict | None:
        """Disegno di un prodotto: per codice (anche senza lettere finali o 'OP'), poi per parole del nome."""
        cand = []
        for c in filter(None, [codice] + re.findall(r"\b(?:OP)?\d{4,7}[A-Z]{0,3}\b", nome.upper())):
            c = c.upper()
            for v in (c, c.removeprefix("OP"), re.sub(r"[A-Z]+$", "", c)):
                cand += self._per_codice.get(v, [])
            if cand:
                break
        if not cand and nome and re.search(r"\d{4,}", f"{codice} {nome}"):
            # codice non in libreria: solo un disegno dello stesso tipo di prodotto (es. un altro elettropistone,
            # negli schemi il disegno è lo stesso), mai uno che somiglia solo per parole come "serie" o "sicurezza"
            tipi = [p for p in PAROLE if p in nome.lower()]
            cand = [(0, h) for h, v in self.voci.items() if v["nome"] and len(v["ancore"]) >= 2
                    and tipi and tipi[0] in v["nome"].lower()]
        elif not cand and nome:
            parole = [w for w in re.findall(r"\w{4,}", nome.lower())]
            cand = [(0, h) for h, v in self.voci.items() if v["nome"] and v["ancore"]
                    and sum(w[:6] in v["nome"].lower() for w in parole) >= max(1, len(parole) // 2)]
        tutti = cand
        cand = [t for t in cand if not self.voci[t[1]].get("parte")]
        h = self._migliore(cand, nome)
        if not h:
            return None
        if len(self.voci[h]["ancore"]) < 2:
            # disegno senza morsetti (es. il corpo della tastiera): si usa la sua parte con i morsetti
            # (es. la centralina), che negli schemi gli sta accanto
            parti = [t for t in tutti if self.voci[t[1]].get("parte") and len(self.voci[t[1]]["ancore"]) >= 3]
            h = self._migliore(parti, nome) or h
        v = self.voci[h]
        return {**v, "id": h, "file": str(self.cartella / "img" / v["immagine"])}
