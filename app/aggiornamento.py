"""Pausa dell'assistente mentre aggiorna_indici.bat rifà gli indici.

Il .bat crea <DatiAzienda>/aggiornamento_in_corso.txt all'inizio e lo cancella alla fine. Finché il file c'è,
l'assistente chiude i file degli indici (così lo script può riscriverli) e a chi lo usa risponde che il sistema
è occupato; quando il file sparisce ricarica tutto da solo, con storico e indici nuovi."""
from __future__ import annotations

from pathlib import Path

NOME = "aggiornamento_in_corso.txt"


def in_corso(cartella: Path | None) -> str | None:
    if not cartella:
        return None
    f = Path(cartella) / NOME
    if not f.exists():
        return None
    try:
        inizio = f.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        inizio = ""
    return ("Il sistema sta aggiornando gli indici dei documenti e dello storico"
            + (f" (iniziato {inizio})" if inizio else "")
            + ". Attendi che abbia terminato e riprova tra qualche minuto.")


def rilascia(c) -> None:
    """Chiude le connessioni ai database degli indici."""
    for chiave in ("indice_documenti",):
        ogg = (getattr(c, "extra", None) or {}).get(chiave)
        db = getattr(ogg, "db", None)
        if db is not None:
            try:
                db.close()
            except Exception:  # noqa: BLE001
                pass


PAGINA = """<!doctype html><html lang="it"><head><meta charset="utf-8"><meta http-equiv="refresh" content="30">
<title>Aggiornamento in corso</title><style>body{{font-family:sans-serif;display:flex;align-items:center;
justify-content:center;height:90vh;background:#f6f7f9}} div{{background:#fff;border:1px solid #ccd;border-radius:10px;
padding:30px 40px;max-width:560px;text-align:center}} h1{{font-size:20px;color:#a60}}</style></head><body><div>
<h1>Sistema occupato</h1><p>{msg}</p><p style="color:#777;font-size:13px">La pagina si ricarica da sola ogni 30
secondi e torna disponibile appena l'aggiornamento è finito.</p></div></body></html>"""
