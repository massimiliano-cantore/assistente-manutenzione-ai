"""Conversione in PDF dei file che il browser non sa mostrare (LibreOffice: odg, odt, ods, odp; Office vecchi).

Serve LibreOffice installato sul PC (soffice). I PDF convertiti stanno in una cache e si rifanno solo se
il file originale cambia. Senza LibreOffice il file si scarica e si apre con il programma del PC.
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)

# il browser li mostra così come sono
NEL_BROWSER = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".txt", ".md", ".csv", ".log",
               ".htm", ".html", ".mp4", ".webm", ".mp3", ".wav", ".json", ".xml"}
# LibreOffice li converte in PDF
# fogli di calcolo: pagina web con la tabella intera (in PDF le colonne finiscono su pagine diverse)
FOGLI = {".xls", ".xlsx", ".xlsm", ".ods"}
DA_CONVERTIRE = {".odg", ".odt", ".odp", ".doc", ".docx", ".ppt", ".pptx",
                 ".pps", ".ppsx", ".rtf", ".vsd", ".vsdx", ".dxf", ".wmf", ".emf"}
# immagini che il browser non mostra: in PNG con Pillow
IMMAGINI_DA_CONVERTIRE = {".tif", ".tiff"}
# testi con estensioni tecniche (firmware, sorgenti, configurazioni): mostrati come testo
COME_TESTO = {".hex", ".c", ".h", ".cpp", ".asm", ".s", ".ini", ".cfg", ".yaml", ".yml", ".bat", ".py", ".net",
              ".lst", ".map"}
PERCORSI_WINDOWS = [r"C:\Program Files\LibreOffice\program\soffice.exe",
                    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"]


def trova_soffice() -> str | None:
    if os.getenv("SOFFICE"):
        return os.environ["SOFFICE"]
    for nome in ("soffice", "libreoffice"):
        if p := shutil.which(nome):
            return p
    return next((p for p in PERCORSI_WINDOWS if Path(p).exists()), None)


def in_pdf(f: Path, cache: Path) -> Path | None:
    """PDF del file (dalla cache se aggiornato); None se non si può convertire."""
    soffice = trova_soffice()
    if not soffice:
        return None
    st = f.stat()
    chiave = hashlib.sha1(f"{f.resolve()}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()[:16]
    uscita = cache / chiave
    pdf = uscita / (f.stem + ".pdf")
    if pdf.exists():
        return pdf
    uscita.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(uscita), str(f)],
                       check=True, timeout=120, capture_output=True)
    except (subprocess.SubprocessError, OSError) as e:
        log.warning("conversione in PDF non riuscita per %s: %s", f.name, e)
        return None
    return pdf if pdf.exists() else None


def in_png(f: Path, cache: Path) -> Path | None:
    try:
        from PIL import Image
    except ImportError:
        return None
    st = f.stat()
    chiave = hashlib.sha1(f"{f.resolve()}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()[:16]
    png = cache / chiave / (f.stem + ".png")
    if png.exists():
        return png
    png.parent.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(f) as im:
            im.save(png)
    except Exception as e:  # noqa: BLE001
        log.warning("immagine non convertita %s: %s", f.name, e)
        return None
    return png


def apri_sul_pc(f: Path) -> bool:
    """Apre il file con il programma associato del PC (Altium, AutoCAD, ...). Solo Windows."""
    if os.name != "nt":
        return False
    try:
        os.startfile(str(f))  # type: ignore[attr-defined]  # noqa: S606
        return True
    except OSError as e:
        log.warning("apertura non riuscita %s: %s", f.name, e)
        return False


PAGINA_FOGLIO = """<!doctype html><html lang="it"><head><meta charset="utf-8"><title>{titolo}</title><style>
body{{font-family:system-ui,sans-serif;margin:0;background:#f6f7f9}}
header{{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:8px 14px;z-index:2}}
h1{{font-size:16px;margin:0 0 6px}} nav a{{margin-right:6px;padding:3px 10px;border:1px solid #ccc;border-radius:12px;
font-size:13px;color:#1a73e8;text-decoration:none;background:#fff}}
h2{{font-size:14px;margin:18px 14px 6px}} .tab{{overflow:auto;margin:0 14px 18px;background:#fff}}
table{{border-collapse:collapse;font-size:12px}} td,th{{border:1px solid #ddd;padding:3px 6px;white-space:nowrap;
vertical-align:top}} tr:nth-child(even){{background:#fafafa}} th{{background:#eef2f7;position:sticky;top:0}}
</style></head><body><header><h1>{titolo}</h1><nav>{indice}</nav></header>{fogli}</body></html>"""


def in_html_foglio(f: Path, cache: Path) -> Path | None:
    """Foglio di calcolo -> pagina web con tutti i fogli e tutte le colonne, scorrevole."""
    import html as h

    import pandas as pd
    st = f.stat()
    chiave = hashlib.sha1(f"{f.resolve()}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()[:16]
    out = cache / chiave / (f.stem + ".html")
    if out.exists():
        return out
    try:
        fogli = pd.read_excel(f, sheet_name=None, header=None, dtype=str)
    except Exception as e:  # noqa: BLE001 - es. .ods senza odfpy: si prova LibreOffice
        log.info("foglio non letto con pandas %s: %s", f.name, e)
        return _html_libreoffice(f, cache / chiave)
    parti, indice = [], []
    for i, (nome, df) in enumerate(fogli.items()):
        df = df.dropna(how="all").dropna(axis=1, how="all").fillna("")
        indice.append(f'<a href="#f{i}">{h.escape(str(nome))}</a>')
        tabella = df.to_html(index=False, header=False, border=0, escape=True)
        parti.append(f'<h2 id="f{i}">{h.escape(str(nome))}</h2><div class="tab">{tabella}</div>')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(PAGINA_FOGLIO.format(titolo=h.escape(f.name), indice="".join(indice), fogli="".join(parti)),
                   encoding="utf-8")
    return out


def _html_libreoffice(f: Path, uscita: Path) -> Path | None:
    soffice = trova_soffice()
    if not soffice:
        return None
    uscita.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run([soffice, "--headless", "--convert-to", "html", "--outdir", str(uscita), str(f)],
                       check=True, timeout=120, capture_output=True)
    except (subprocess.SubprocessError, OSError):
        return None
    html = uscita / (f.stem + ".html")
    return html if html.exists() else None
