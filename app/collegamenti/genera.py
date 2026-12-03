"""Genera lo schema di collegamento tra due prodotti con l'LLM (e la ricerca web per i prodotti esterni),
aggiunge i componenti necessari (relè, alimentatori, diodi, fusibili...), fa i controlli e disegna il PDF."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

PROMPT = """Sei un tecnico elettrico esperto di sistemi di controllo accessi (serrature, elettroserrature,
elettropistoni, consolle, lettori, alimentatori). Devi progettare lo schema di collegamento tra:
  A = {a}
  B = {b}
Richieste del tecnico: {richieste}

Dati che l'azienda ha già (schede, connettori e segnali dagli schemi, passaggi di istruzioni e documenti):
{dati}

Per i prodotti di cui l'azienda non ha dati (prodotti di altri produttori) CERCA SU INTERNET il manuale o la
scheda tecnica e ricavane morsetti, tensioni, assorbimenti, tipo di contatti. Cita le fonti.

Regole:
- Collega solo morsetti che esistono nei dati o nei manuali trovati. Ogni collegamento deve avere la sua fonte.
  Se un morsetto non è documentato, mettilo lo stesso ma con "verificato": false.
- Se i due prodotti non sono compatibili direttamente (tensioni diverse, corrente troppo alta per un'uscita,
  contatto NA invece di NC, carico induttivo, uscita open collector, alimentazione mancante) NON limitarti a
  segnalarlo: AGGIUNGI i componenti necessari (relè con bobina e contatti adatti, alimentatore, diodo di
  ricircolo, varistore, fusibile, resistenza, convertitore DC/DC...) con le specifiche, e collegali.
- Indica per ogni filo la sezione e un colore consigliato coerenti con il segnale (es. rosso +, nero -).
- Per i prodotti l'azienda indica sempre il "codice" articolo e usa come nomi dei morsetti le sigle stampate sulla
  scheda (es. +DC, -DC, NA, COM, APER, GND): servono per trovare il morsetto sul disegno del prodotto.
- Usa gli id: "A" e "B" per i due prodotti, "K1", "PS1", "D1", "F1"... per i componenti aggiunti.

Prima del JSON scrivi al massimo 5 righe (le ricerche fatte), niente altro: lo schema deve stare tutto nella
risposta. Rispondi alla fine con UN SOLO oggetto JSON (niente altro testo dopo), con questa struttura:
{{
 "titolo": "...",
 "dispositivi": [
   {{"id": "A", "nome": "...", "produttore": "...", "codice": "codice articolo se noto", "aggiunto": false,
     "tipo": "scheda|alimentatore|batteria|rele|pulsante|serratura|elettropistone|elettromaniglia|sensore|
              lettore|semaforo|altro (uno solo)",
     "specifiche": "...",
     "morsetti": [{{"nome": "...", "descrizione": "...", "tensione": "es. 12Vdc",
                   "tipo": "alimentazione|massa|ingresso|uscita|contatto|altro"}}]}}
 ],
 "collegamenti": [
   {{"da": "A:nome morsetto", "a": "K1:nome morsetto", "segnale": "...", "filo": "es. rosso 0,75 mm²",
     "fonte": "documento o link", "verificato": true}}
 ],
 "note": ["avvertenze per l'installatore"],
 "fonti": [{{"titolo": "...", "url": "..."}}]
}}"""


def _testo(risposta) -> str:
    c = risposta.content
    if isinstance(c, str):
        return c
    # con la ricerca web il testo arriva in più blocchi (spezzati dove ci sono le citazioni): vanno uniti
    # senza aggiungere nulla, altrimenti il JSON si rompe a metà di una stringa
    return "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")


def _ripulisci(testo: str) -> str:
    testo = re.sub(r"```(?:json)?", "", testo)
    testo = re.sub(r"(?m)^\s*//.*$", "", testo)                 # commenti
    testo = re.sub(r",\s*([}\]])", r"\1", testo)                 # virgole finali
    return testo.replace("“", '"').replace("”", '"')


def estrai_json(testo: str) -> dict:
    """L'ultimo oggetto JSON della risposta (prima può esserci il ragionamento)."""
    try:
        return _estrai(testo)
    except ValueError:
        return _estrai(_ripulisci(testo))


def _estrai(testo: str) -> dict:
    dec = json.JSONDecoder(strict=False)
    trovato = None
    for m in re.finditer(r"\{", testo):
        try:
            obj, _ = dec.raw_decode(testo, m.start())
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "collegamenti" in obj and "dispositivi" in obj:
            trovato = obj
    if trovato is None:
        raise ValueError("la risposta non contiene lo schema in formato JSON")
    return trovato


def llm_senza_ricerca(cfg):
    """Claude con risposte lunghe (lo schema in JSON può essere grande), senza ricerca web."""
    if cfg.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=cfg.modello, api_key=cfg.api_key, max_tokens=12000, timeout=300, max_retries=1)
    from app.agente.grafo import crea_llm_semplice
    return crea_llm_semplice(cfg)


def llm_con_ricerca(cfg):
    """Claude con la ricerca web lato server (per i prodotti esterni); con altri fornitori, senza ricerca."""
    if cfg.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        llm = ChatAnthropic(model=cfg.modello, api_key=cfg.api_key, max_tokens=12000, timeout=300, max_retries=1)
        return llm.bind_tools([{"type": "web_search_20250305", "name": "web_search", "max_uses": 6}])
    from app.agente.grafo import crea_llm_semplice
    return crea_llm_semplice(cfg)


# --- controlli ------------------------------------------------------------------------------------------------

def _tensione(t: str) -> tuple[float, str] | None:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*V\s*(ac|dc|~|cc|ca)?", str(t or ""), re.I)
    if not m:
        return None
    tipo = (m[2] or "").lower()
    tipo = "ac" if tipo in ("ac", "~", "ca") else ("dc" if tipo in ("dc", "cc") else "")
    return float(m[1].replace(",", ".")), tipo


def controlla(schema: dict) -> list[str]:
    """Controlli automatici sui dati dello schema: morsetti inesistenti, tensioni diverse sullo stesso filo,
    collegamenti non verificati."""
    morsetti = {}
    for d in schema.get("dispositivi", []):
        for m in d.get("morsetti", []):
            morsetti[f"{d['id']}:{m['nome']}"] = m
    avvisi = []
    for c in schema.get("collegamenti", []):
        for lato in ("da", "a"):
            if c.get(lato) not in morsetti:
                avvisi.append(f"Collegamento {c.get('da')} → {c.get('a')}: morsetto {c.get(lato)} non descritto")
        ta, tb = _tensione(morsetti.get(c.get("da"), {}).get("tensione")), \
            _tensione(morsetti.get(c.get("a"), {}).get("tensione"))
        # un morsetto 0 V / negativo collegato all'ingresso di alimentazione di un prodotto a 12 V è normale
        neg = any(re.search(r"(^|[^\w])(0 ?v|gnd|-|neg|massa)", str(x).lower())
                  for x in (c.get("da"), c.get("a"), c.get("segnale", "")))
        if ta and tb and (ta[0] == 0 or tb[0] == 0) and neg:
            ta = None
        if ta and tb and (abs(ta[0] - tb[0]) > 0.15 * max(ta[0], tb[0]) or (ta[1] and tb[1] and ta[1] != tb[1])):
            avvisi.append(f"Tensioni diverse sullo stesso filo: {c['da']} ({ta[0]:g}V{ta[1]}) → "
                          f"{c['a']} ({tb[0]:g}V{tb[1]})")
        if not c.get("verificato", True):
            avvisi.append(f"Da verificare: {c.get('da')} → {c.get('a')} (morsetto non documentato)")
    return avvisi


def slug(t: str) -> str:
    return re.sub(r"[^\w.-]+", "_", t).strip("_")[:60]


def genera(a: str, b: str, richieste: str, dati_a: dict, dati_b: dict, llm, cartella: Path,
           immagine_per=None, cartella_img: Path | None = None, libreria=None, llm_visione=None,
           llm_json=None) -> dict:
    """Genera lo schema, lo controlla, lo disegna. Restituisce i percorsi e un riassunto."""
    from app.collegamenti.disegno import disegna
    dati = json.dumps({"A": dati_a, "B": dati_b}, ensure_ascii=False)[:30000]
    domanda = PROMPT.format(a=a, b=b, richieste=richieste or "nessuna", dati=dati)
    testo = _testo(llm.invoke(domanda))
    cartella.mkdir(parents=True, exist_ok=True)
    (cartella / "ultima_risposta.txt").write_text(testo, encoding="utf-8")     # per capire eventuali errori
    try:
        schema = estrai_json(testo)
    except ValueError:
        # seconda possibilità: si chiede di riscrivere solo il JSON partendo dalla risposta data (senza ricerca)
        from langchain_core.messages import AIMessage, HumanMessage
        correttore = llm_json or llm
        r = correttore.invoke([HumanMessage(content=domanda), AIMessage(content=testo[-30000:] or "(vuota)"),
                               HumanMessage(content="Riscrivi ora SOLO l'oggetto JSON completo e valido con la "
                                                    "struttura richiesta, senza testo prima o dopo.")])
        schema = estrai_json(_testo(r))
    schema["controlli"] = controlla(schema)
    schema["generato"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    schema["stato"] = "BOZZA - DA VERIFICARE"
    schema["prodotti"] = [a, b]
    schema["richieste"] = richieste
    nome = slug(f"collegamento_{a}_{b}_{datetime.now():%Y%m%d_%H%M}")
    if libreria is not None and libreria.voci:       # disegni veri dai vostri schemi .odg
        from app.collegamenti.abbina import abbina
        for d in schema.get("dispositivi", []):
            # componenti aggiunti senza codice (fusibili, diodi, relè generici): niente disegni presi a caso
            if d.get("aggiunto") and not d.get("codice") and \
                    not any(t in f"{d.get('tipo', '')} {d.get('nome', '')}".lower() for t in ("aliment", "batter")):
                continue
            voce = libreria.trova(str(d.get("codice") or ""), str(d.get("nome") or ""))
            if not voce:
                continue
            nomi = [m["nome"] for m in d.get("morsetti", [])]
            try:
                mappa = abbina(llm_visione, voce, d.get("nome", ""), nomi, libreria.cartella / "abbinamenti.json") \
                    if llm_visione is not None else {}
            except Exception:  # noqa: BLE001 - senza abbinamento i morsetti vanno sul bordo, segnalati
                mappa = {}
            d["disegno"] = {"file": voce["file"], "ancore": voce["ancore"], "dim_cm": voce["dim_cm"], "mappa": mappa}
    for d in schema.get("dispositivi", []):          # disegno vero del prodotto, se c'è
        if immagine_per and not d.get("aggiunto") and not d.get("disegno"):
            img = immagine_per(str(d.get("codice") or ""), str(d.get("nome") or ""))
            if img:
                d["immagine"] = str(img)
    (cartella / f"{nome}.json").write_text(json.dumps(schema, ensure_ascii=False, indent=1), encoding="utf-8")
    disegna(schema, cartella / f"{nome}.pdf", cartella_img)
    return {"nome": nome, "pdf": f"{nome}.pdf", "titolo": schema.get("titolo", ""),
            "componenti_aggiunti": [f"{d['id']} {d['nome']} ({d.get('specifiche', '')})"
                                    for d in schema["dispositivi"] if d.get("aggiunto")],
            "collegamenti": len(schema.get("collegamenti", [])), "controlli": schema["controlli"],
            "note": schema.get("note", []), "fonti": schema.get("fonti", [])}
