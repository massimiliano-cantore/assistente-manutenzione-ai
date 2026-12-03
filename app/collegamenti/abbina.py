"""Abbina i morsetti di un prodotto ai punti del suo disegno dove arrivano i fili negli schemi esistenti:
si mostra all'AI il disegno con i punti numerati e la lista dei morsetti, e si chiede quale punto è quale
(le sigle dei morsetti sono scritte sul disegno). Il risultato si salva nella libreria e non si richiede più."""
from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def immagine_con_punti(file_img: str, ancore: list, massimo: int = 40) -> bytes:
    im = Image.open(file_img).convert("RGB")
    s = 1000 / max(im.size)          # anche ingrandita: le sigle dei morsetti devono essere leggibili
    im = im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS)
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.load_default(size=18)
    except TypeError:
        font = ImageFont.load_default()
    for i, (x, y, *_r) in enumerate(ancore[:massimo], 1):
        px, py = x * im.width, y * im.height
        d.ellipse((px - 9, py - 9, px + 9, py + 9), outline=(220, 0, 0), width=2)
        d.text((px + 10, py - 8), str(i), fill=(220, 0, 0), font=font)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def abbina(llm, voce: dict, nome_prodotto: str, morsetti: list[str], cache: Path | None = None) -> dict[str, int]:
    """{nome morsetto: indice ancora (0-based)} per i morsetti riconosciuti."""
    chiave = f"{voce['id']}|{'|'.join(sorted(morsetti))}"
    archivio = {}
    if cache and cache.exists():
        archivio = json.loads(cache.read_text(encoding="utf-8"))
        if chiave in archivio:
            return archivio[chiave]
    if not voce.get("ancore") or not morsetti:
        return {}
    from langchain_core.messages import HumanMessage
    png = base64.b64encode(immagine_con_punti(voce["file"], voce["ancore"])).decode()
    testo = (f"Questo è il disegno del prodotto '{nome_prodotto}' preso dai nostri schemi di connessione. I cerchi "
             "rossi numerati sono i punti dove nei nostri schemi arrivano i fili (i morsetti). Leggendo le sigle "
             f"scritte sul disegno vicino ai punti, dimmi quale numero corrisponde a ciascuno di questi morsetti: "
             f"{json.dumps(morsetti, ensure_ascii=False)}. Se un morsetto non corrisponde a nessun punto metti null. "
             "Rispondi solo con un oggetto JSON {\"morsetto\": numero o null}.")
    immagine = {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}}
    r = llm.invoke([HumanMessage(content=[{"type": "text", "text": testo}, immagine])])
    t = r.content if isinstance(r.content, str) else "".join(b.get("text", "") for b in r.content
                                                             if isinstance(b, dict))
    m = re.search(r"\{.*\}", t, re.S)
    out = {}
    if m:
        try:
            for k, v in json.loads(m.group()).items():
                if isinstance(v, int) and 1 <= v <= min(40, len(voce["ancore"])):
                    out[k] = v - 1
        except json.JSONDecodeError:
            pass
    if cache:
        archivio[chiave] = out
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(archivio, ensure_ascii=False), encoding="utf-8")
    return out
