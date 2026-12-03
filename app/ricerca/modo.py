"""Sceglie da solo come cercare, guardando la domanda, senza chiamare modelli (veloce e gratis).

- esatta:    solo codici, sigle o seriali (SCA4660, 3560035, U5): conta la corrispondenza esatta
- semantica: solo una descrizione a parole ("la serratura scatta ma non apre"): conta il significato,
             con un piccolo peso alle parole esatte per non perdere i documenti che le contengono
- ibrida:    codici e descrizione insieme, o una parola sola: i due metodi pesano uguale

Le domande che vanno calcolate (quante volte, quali articoli usano, da dove arriva il segnale...) non sono
ricerche di documenti: vengono segnalate con serve_agente, perché le risolve l'assistente con SQL e netlist.

La fusione dei risultati usa RRF (Reciprocal Rank Fusion) pesata: conta la posizione nelle due classifiche, non
i punteggi, che hanno scale diverse (BM25 contro similarità del coseno).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

MODI = ("esatta", "semantica", "ibrida")
PESI = {"esatta": (1.0, 0.0), "ibrida": (0.5, 0.5), "semantica": (0.2, 0.8)}   # (parole esatte, significato)
K_RRF = 60

# codice articolo o ricambio: contiene almeno 3 cifre (3560035, SCA4660, 1407/1811, SP112A)
CODICE = re.compile(r"^[\w./-]*\d[\w./-]*$")
# sigla di componente sullo schema: lettere + numero corto (U5, R12, K1, Q3, CN2, TP4)
SIGLA = re.compile(r"^[a-z]{1,3}\d{1,3}$", re.IGNORECASE)
PAROLE_VUOTE = set("""trova trovami cerca cercami cercare dammi dai mostra mostrami fammi vedere voglio vorrei serve
servono mi ci si il lo la i gli le un uno una di del dello della dei degli delle da dal dallo dalla dai dagli dalle
in nel nello nella nei negli nelle con col coi su sul sullo sulla sui sugli sulle per tra fra a al allo alla ai agli
alle e ed o od che chi cosa quale quali dove come c è e' ha hanno sono c'è tutti tutte tutto ogni anche non ma
trovo trovare sta stanno posso devo prendo scaricare dov dov'è dov'e
documento documenti file per favore grazie""".split())
# domande da calcolare: conteggi, elenchi incrociati, percorsi sullo schema, andamenti
CALCOLO = re.compile(
    r"\b(quante volte|quanti|quante|quanto spesso|numero di|conta|percentuale|media|andamento|"
    r"quali (articoli|prodotti|schede) (usano|montano|hanno|contengono)|dove (è|e'|viene) (usato|montato)|"
    r"da dove arriva|dove va|a cosa è collegat\w*|collegat\w* al pin|che pin|quale pin|"
    r"più guast\w*|meno guast\w*|guasti più frequenti|classifica)\b", re.IGNORECASE)


@dataclass
class Scelta:
    modo: str                      # esatta | semantica | ibrida
    motivo: str                    # frase breve da mostrare al tecnico
    codici: list[str] = field(default_factory=list)
    parole: list[str] = field(default_factory=list)
    peso_esatto: float = 0.5
    peso_semantico: float = 0.5
    serve_agente: bool = False     # domanda da calcolare: meglio chiederla all'assistente
    scelto_da: str = "automatico"  # automatico | tecnico

    def dict(self) -> dict:
        return asdict(self)


def _analizza(testo: str) -> tuple[list[str], list[str]]:
    codici, parole = [], []
    for w in re.findall(r"[\w./'-]+", testo):
        w = w.strip(".'-")
        if not w or w.lower() in PAROLE_VUOTE:
            continue
        if (CODICE.match(w) and len(re.sub(r"\D", "", w)) >= 3) or SIGLA.match(w):
            codici.append(w.upper())
        elif len(w) > 2:
            parole.append(w.lower())
    return list(dict.fromkeys(codici)), list(dict.fromkeys(parole))


def scegli_modo(testo: str, forzato: str | None = None) -> Scelta:
    """Modo di ricerca per una domanda. 'forzato' (esatta/semantica/ibrida) è la scelta manuale del tecnico."""
    codici, parole = _analizza(testo)
    serve_agente = bool(CALCOLO.search(testo))
    if forzato in MODI:
        pe, ps = PESI[forzato]
        return Scelta(forzato, "scelta manuale", codici, parole, pe, ps, serve_agente, "tecnico")
    if codici and not parole:
        modo, motivo = "esatta", "solo codici (" + ", ".join(codici[:3]) + "): contano le corrispondenze esatte"
    elif codici:
        elenco = ", ".join(codici[:3])
        modo, motivo = "ibrida", f"i documenti devono contenere {elenco}; la descrizione li ordina per pertinenza"
    elif len(parole) >= 2:
        modo, motivo = "semantica", "descrizione senza codici: trova anche testi scritti con parole diverse"
    else:
        modo, motivo = "ibrida", "parola singola: conta sia la parola esatta sia il significato"
    pe, ps = PESI[modo]
    return Scelta(modo, motivo, codici, parole, pe, ps, serve_agente)


def alternativa(scelta: Scelta) -> str:
    """Il modo da proporre nel link "cerca invece...": per significato se si è cercato esatto, e viceversa."""
    return "semantica" if scelta.modo == "esatta" else "esatta"


def fondi(esatti: list[str], semantici: list[str], scelta: Scelta, limite: int | None = None) -> list[dict]:
    """Fusione RRF pesata di due classifiche di identificativi (il primo è il migliore).
    Restituisce [{"id", "punteggio", "trovato_per"}] dal migliore; trovato_per = esatto | significato | entrambi."""
    punti: dict[str, float] = {}
    per: dict[str, set] = {}
    liste = ((scelta.peso_esatto, esatti, "esatto"), (scelta.peso_semantico, semantici, "significato"))
    for peso, lista, nome in liste:
        if peso <= 0:
            continue
        for pos, i in enumerate(dict.fromkeys(lista)):
            punti[i] = punti.get(i, 0.0) + peso / (K_RRF + pos + 1)
            per.setdefault(i, set()).add(nome)
    ordine = sorted(punti, key=lambda i: punti[i], reverse=True)[:limite]
    return [{"id": i, "punteggio": round(punti[i] * 1000, 3),
             "trovato_per": "entrambi" if len(per[i]) == 2 else next(iter(per[i]))} for i in ordine]
