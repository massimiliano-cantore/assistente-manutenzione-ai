"""Servizio dell'assistente: un turno di conversazione, la conferma delle azioni e la raccolta dei passi.

Restituisce sempre, oltre alla risposta, i passi eseguiti (strumenti, argomenti, esiti): l'interfaccia li mostra
sotto ogni risposta, così il tecnico vede da dove vengono i dati.
"""
from __future__ import annotations

import json
import logging
import math
import re
import uuid
from dataclasses import asdict, dataclass, field

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from app.osservabilita import CONFERME, RICHIESTE, STRUMENTI, TOKEN, Cronometro, callback_tracciamento

log = logging.getLogger("assistente")


@dataclass
class Risposta:
    thread_id: str
    testo: str
    passi: list[dict] = field(default_factory=list)
    in_attesa_di_conferma: dict | None = None
    secondi: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


_NOMI = {"anthropic": "Claude (Anthropic)", "groq": "Groq", "openai": "OpenAI", "ollama": "Ollama"}


def _attesa(t: str) -> str:
    """Tempo di attesa suggerito dal fornitore ("try again in 16.36s" / "retry after 20"), già arrotondato."""
    m = re.search(r"(?:try again in|retry after)\s*(?:(\d+)m)?\s*([\d.]+)\s*s?", t)
    if not m:
        return "tra un minuto"
    secondi = int(m.group(1) or 0) * 60 + math.ceil(float(m.group(2)))
    return f"tra {secondi} secondi" if secondi < 120 else f"tra {math.ceil(secondi / 60)} minuti"


def messaggio_errore(e: Exception, provider: str | None = None) -> str:
    """Messaggio comprensibile per il tecnico sugli errori più comuni del fornitore del modello.

    L'ordine dei controlli conta: un 429 di Groq contiene un link a ".../settings/billing", quindi il limite di
    richieste va riconosciuto prima dei problemi di credito. In fondo al messaggio c'è il motivo tecnico originale.
    """
    t = str(e).lower()
    nome = _NOMI.get((provider or "").lower(), "del modello")
    fornitore = f"di {nome}" if nome != "del modello" else nome
    if "429" in t or "rate limit" in t or "rate_limit" in t:
        quale = "al giorno" if "per day" in t else "al minuto" if "per minute" in t else ""
        testo = (f"Limite di richieste {fornitore} raggiunto{' (' + quale + ')' if quale else ''}: "
                 f"riprova {_attesa(t)}.")
    elif "overloaded" in t or "529" in t or "503" in t:
        testo = f"Il servizio {fornitore} è sovraccarico in questo momento: riprova tra un minuto."
    elif "credit balance" in t or "insufficient_quota" in t or "insufficient credit" in t:
        dove = " dalla Console Anthropic (Settings > Billing)" if provider == "anthropic" else ""
        testo = (f"Il credito {fornitore} è esaurito: ricaricalo{dove} e riprova. "
                 "La ricerca nei documenti (Cerca) funziona comunque.")
    elif "web_search" in t or "web search" in t:
        testo = "La ricerca web di Claude non è abilitata per questo account: va attivata nella Console Anthropic."
    elif "401" in t or "authentication" in t or "invalid api key" in t or "invalid x-api-key" in t:
        testo = f"La chiave API {fornitore} non è valida o è scaduta: controlla la chiave nel file .env."
    elif "timeout" in t or "timed out" in t:
        testo = "La richiesta ha impiegato troppo tempo: riprova, o semplifica la domanda."
    else:
        testo = "Si è verificato un errore nel servizio. Riprova tra poco."
    return f"{testo}\n\nDettaglio tecnico: {_dettaglio(e)}"


def _dettaglio(e: Exception) -> str:
    """Motivo originale, accorciato e senza indirizzi (i link dei fornitori distraggono e possono contenere ID)."""
    d = re.sub(r"https?://\S+", "", str(e)).strip()
    return (d[:200] + "…") if len(d) > 200 else d or type(e).__name__


def testo_di(contenuto) -> str:
    """Testo della risposta: i modelli Claude restituiscono una lista di blocchi (ragionamento, testo...):
    si tengono solo i blocchi di testo."""
    if isinstance(contenuto, str):
        return contenuto
    parti = [b.get("text", "") if isinstance(b, dict) else str(b) for b in contenuto
             if not isinstance(b, dict) or b.get("type") == "text"]
    return "\n".join(p for p in parti if p)


def _contenuto(m: ToolMessage):
    try:
        return json.loads(m.content)
    except (TypeError, json.JSONDecodeError):
        return m.content


class Assistente:
    def __init__(self, grafo, max_passi: int = 8, firma: dict | None = None):
        self.grafo = grafo
        self.limite = 2 * max_passi + 1   # ogni passo = nodo agente + nodo strumenti
        self.firma = firma or {}

    def _config(self, thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": self.limite,
                "callbacks": callback_tracciamento(), "metadata": {"thread_id": thread_id, **self.firma}}

    def chiedi(self, messaggio: str, thread_id: str | None = None) -> Risposta:
        thread_id = thread_id or uuid.uuid4().hex
        if self.in_attesa(thread_id):
            # una nuova domanda mentre un'azione aspetta conferma vale come rifiuto dell'azione
            return self._esegui(Command(resume={"approvato": False}), thread_id,
                                dopo=lambda: self._esegui({"messages": [HumanMessage(messaggio)]}, thread_id))
        return self._esegui({"messages": [HumanMessage(messaggio)]}, thread_id)

    def conferma(self, thread_id: str, approvato: bool) -> Risposta:
        if not self.in_attesa(thread_id):
            return Risposta(thread_id, "Non c'è nessuna azione in attesa di conferma.")
        CONFERME.labels("approvata" if approvato else "rifiutata").inc()
        return self._esegui(Command(resume={"approvato": approvato}), thread_id)

    def in_attesa(self, thread_id: str) -> dict | None:
        stato = self.grafo.get_state({"configurable": {"thread_id": thread_id}})
        for t in stato.tasks or ():
            for i in t.interrupts or ():
                return i.value
        return None

    def _esegui(self, ingresso, thread_id: str, dopo=None) -> Risposta:
        cfg = self._config(thread_id)
        prima = len(self.grafo.get_state(cfg).values.get("messages", []))
        try:
            with Cronometro() as c:
                try:
                    self.grafo.invoke(ingresso, cfg)
                except GraphRecursionError:
                    self._chiudi_con_quello_che_ha(cfg)
        except Exception as e:
            RICHIESTE.labels("errore").inc()
            log.exception("turno fallito", extra={"evento": {"thread_id": thread_id, "errore": str(e)[:300]}})
            return Risposta(thread_id, messaggio_errore(e, self.firma.get("provider")),
                            secondi=round(c.secondi, 2) if hasattr(c, "secondi") else 0.0)
        if dopo:
            return dopo()
        nuovi = self.grafo.get_state(cfg).values.get("messages", [])[prima:]
        passi, testo = self._passi(nuovi)
        attesa = self.in_attesa(thread_id)
        RICHIESTE.labels("in_attesa" if attesa else "ok").inc()
        r = Risposta(thread_id, testo if not attesa else "", passi, attesa, round(c.secondi, 2))
        log.info("turno completato", extra={"evento": {
            "thread_id": thread_id, "secondi": r.secondi, "strumenti": [p["strumento"] for p in passi],
            "in_attesa": bool(attesa), **self.firma}})
        return r

    def _chiudi_con_quello_che_ha(self, cfg: dict) -> None:
        """Limite di consultazioni raggiunto: invece di un errore si chiede la risposta con i dati già raccolti.
        Le chiamate a strumenti rimaste senza risultato ricevono un risultato 'non eseguito' (i modelli lo
        richiedono), poi un messaggio chiede di rispondere senza altri strumenti."""
        stato = self.grafo.get_state(cfg).values.get("messages", [])
        fatti = {m.tool_call_id for m in stato if isinstance(m, ToolMessage)}
        sospesi = [tc for m in stato if isinstance(m, AIMessage) for tc in m.tool_calls if tc["id"] not in fatti]
        chiusure = [ToolMessage("non eseguito: raggiunto il limite di consultazioni", tool_call_id=tc["id"],
                                name=tc["name"]) for tc in sospesi]
        nota = HumanMessage("Hai raggiunto il limite di consultazioni per questa domanda. Non usare altri strumenti: "
                            "scrivi ora la risposta con i dati che hai, indica cosa resta da verificare e chiudi "
                            "con le misure da fare.")
        self.grafo.invoke({"messages": chiusure + [nota]}, {**cfg, "recursion_limit": 4})

    @staticmethod
    def _passi(messaggi) -> tuple[list[dict], str]:
        passi, chiamate, testo = [], {}, ""
        for m in messaggi:
            if isinstance(m, AIMessage):
                if m.usage_metadata:
                    TOKEN.labels("input").inc(m.usage_metadata.get("input_tokens", 0))
                    TOKEN.labels("output").inc(m.usage_metadata.get("output_tokens", 0))
                for tc in m.tool_calls:
                    chiamate[tc["id"]] = tc
                if m.content and not m.tool_calls:
                    testo = testo_di(m.content)
            elif isinstance(m, ToolMessage):
                tc = chiamate.get(m.tool_call_id, {})
                errore = m.status == "error"
                STRUMENTI.labels(m.name or "?", "errore" if errore else "ok").inc()
                passi.append({"strumento": m.name, "argomenti": tc.get("args", {}), "esito": _contenuto(m),
                              "errore": errore})
        return passi, testo
