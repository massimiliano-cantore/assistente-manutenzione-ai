"""Strumento dell'agente sull'indice dei documenti dei prodotti (istruzioni, schemi, altri documenti)."""
from __future__ import annotations

from urllib.parse import quote

from langchain_core.tools import tool

from app.documenti.indice import IndiceDocumenti


def crea_strumenti_documenti(indice: IndiceDocumenti) -> list:
    @tool
    def cerca_documenti(testo: str) -> dict:
        """Cerca nei documenti dei prodotti (istruzioni, schemi, BOM, manuali, note) per articolo, codice,
        componente o parola, oppure con una frase (es. "schema di collegamento della 3560035 con la consolle
        71012": i documenti devono riguardare tutti i codici citati; i più pertinenti sono in 'proposti').
        Per il firmware: "firmware <articolo>" (anche abbreviato, es. "firmware 283") restituisce i file .hex/.bin
        in 'proposti', prima le versioni in uso e poi quelle superate nelle cartelle Old.
        Funziona anche con un sintomo descritto a parole ("la serratura scatta ma non apre"): la ricerca è ibrida e
        sceglie da sola tra codici esatti e significato ('ricerca' dice come ha cercato). Per ogni documento
        'trovato_per' dice se contiene le parole esatte o è vicino per significato ('passaggio' = brano pertinente).
        Restituisce titolo, data, percorso e link: usalo per indicare al tecnico le
        istruzioni più recenti o lo schema da consultare."""
        r = indice.cerca_auto(testo, limite=60)

        def breve(d):
            out = {"titolo": d["titolo"], "data": d["data"], "percorso": d["percorso"],
                   "link": "/api/documenti/apri?p=" + quote(d["percorso"]), "trovato_per": d.get("trovato_per")}
            if d.get("passaggio"):
                out["passaggio"] = d["passaggio"]
            if d.get("superato"):
                out["superato"] = "versione superata (cartella Old)"
            return out
        info = r.get("ricerca", {})
        return {"istruzioni_ultima_versione": [breve(d) for d in r["istruzioni"][:5]],
                "schemi": [breve(d) for d in r["schemi"][:8]], "altri": [breve(d) for d in r["altri"][:8]],
                "proposti": [breve(d) for d in r.get("proposti", [])[:5]],
                "totale": r["totale"], "pagina_completa": "/documenti?q=" + quote(testo),
                "ricerca": {"modo": info.get("modo"), "motivo": info.get("motivo")}}

    @tool
    def leggi_documento(percorso: str, cerca: str = "") -> dict:
        """Legge il contenuto di un documento trovato con cerca_documenti (percorso esatto da lì). Con 'cerca'
        (es. "71012 3560035 morsetto") restituisce i passaggi che contengono quelle parole. Usalo per rispondere
        a domande come "come collego X con Y": leggi gli schemi di collegamento e le istruzioni proposti."""
        r = indice.testo(percorso, cerca)
        if "errore" not in r:
            r["link"] = "/api/documenti/apri?p=" + quote(percorso)
        return r

    return [cerca_documenti, leggi_documento]
