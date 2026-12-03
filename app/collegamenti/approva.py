"""Approvazione degli schemi di collegamento: la bozza verificata dal tecnico diventa lo schema approvato
(PDF senza scritta BOZZA + .odg modificabile) nella cartella collegamenti/approvati, e viene riproposta
alla richiesta successiva per gli stessi prodotti."""
from __future__ import annotations

import json
from datetime import datetime
from html import escape
from pathlib import Path


def approva(cartella: Path, nome: str, da: str) -> dict:
    if not da:
        raise ValueError("scrivi il nome di chi approva")
    f = cartella / "bozze" / f"{nome}.json"
    if not f.is_file():
        raise FileNotFoundError(f"bozza {nome} non trovata")
    schema = json.loads(f.read_text(encoding="utf-8"))
    quando = datetime.now().strftime("%d/%m/%Y %H:%M")
    schema["approvato"] = {"da": da, "il": quando}
    schema["stato"] = f"APPROVATO da {da} il {quando}"
    dest = cartella / "approvati"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / f"{nome}.json").write_text(json.dumps(schema, ensure_ascii=False, indent=1), encoding="utf-8")
    from app.collegamenti.disegno import disegna
    disegna(schema, dest / f"{nome}.pdf", cartella / "disegni")
    return {"ok": True, "stato": schema["stato"], "pdf": f"/api/collegamenti/{nome}.pdf",
            "odg": f"/api/collegamenti/{nome}.odg"}


def _norm(t: str) -> str:
    return " ".join(str(t).lower().replace(".", " ").split())


def trova_approvato(cartella: Path, a: str, b: str) -> dict | None:
    """Schema già approvato per la stessa coppia di prodotti (in qualsiasi ordine), il più recente."""
    cerca = {_norm(a), _norm(b)}
    trovati = []
    for f in (cartella / "approvati").glob("*.json"):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if {_norm(x) for x in s.get("prodotti", [])} == cerca:
            trovati.append((f.stat().st_mtime, f.stem, s))
    if not trovati:
        return None
    _, nome, s = max(trovati)
    return {"nome": nome, "titolo": s.get("titolo", ""), "stato": s.get("stato", ""),
            "link": f"/collegamenti/{nome}", "odg": f"/api/collegamenti/{nome}.odg"}


def pagina(cartella: Path, nome: str) -> str:
    approvato = (cartella / "approvati" / f"{nome}.pdf").is_file()
    stato = "approvato" if approvato else "bozza"
    if approvato:
        try:
            stato = json.loads((cartella / "approvati" / f"{nome}.json").read_text(encoding="utf-8"))["stato"]
        except (OSError, ValueError, KeyError):
            pass
    n = escape(nome)
    pulsante = "" if approvato else f"""
 <input id="da" placeholder="Nome di chi approva"> <button onclick="approva()">Approva</button>
 <span id="esito"></span>
 <script>
 document.getElementById('da').value = localStorage.getItem('approva_da') || '';
 async function approva() {{
   const da = document.getElementById('da').value.trim();
   if (!da) {{ alert('Scrivi il tuo nome'); return; }}
   if (!confirm('Confermi di aver verificato lo schema?')) return;
   localStorage.setItem('approva_da', da);
   const r = await fetch('/api/collegamenti/{n}/approva', {{method: 'POST',
     headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify({{da}})}});
   const j = await r.json();
   if (r.ok) location.reload(); else document.getElementById('esito').textContent = j.detail || 'errore';
 }}
 </script>"""
    return f"""<!doctype html><html lang="it"><head><meta charset="utf-8"><title>{n}</title>
<style>body{{font-family:sans-serif;margin:0}} .barra{{padding:8px 12px;background:#f2f4f8;display:flex;
gap:10px;align-items:center;flex-wrap:wrap}} iframe{{width:100%;height:calc(100vh - 50px);border:0}}
.stato{{font-weight:bold;color:{'#070' if approvato else '#c00'}}}</style></head><body>
<div class="barra"><span class="stato">{escape(stato.upper() if not approvato else stato)}</span>
 <a href="/api/collegamenti/{n}.odg">Scarica .odg (modificabile)</a>
 <a href="/api/collegamenti/{n}.pdf" target="_blank">Apri PDF</a>{pulsante}</div>
<iframe src="/api/collegamenti/{n}.pdf"></iframe></body></html>"""
