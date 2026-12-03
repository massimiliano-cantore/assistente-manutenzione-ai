"""Strumenti dell'agente per la conoscenza che cresce con l'uso (cause trovate dai tecnici)."""
from __future__ import annotations

from langchain_core.tools import tool

from app.conoscenza import CauseTecnici


def crea_strumenti_conoscenza(cause: CauseTecnici) -> list:
    @tool
    def registra_causa_trovata(prodotto: str, sintomo: str, causa: str, soluzione: str = "",
                               tecnico: str = "") -> dict:
        """Salva la causa di un guasto che il TECNICO dice di aver trovato (es. 'era il condensatore C12 gonfio'),
        anche se non era tra quelle proposte. Chiamalo solo quando il tecnico afferma di averla trovata, non per
        ipotesi tue. prodotto: codice articolo o nome; sintomo: il problema come descritto; soluzione: cosa ha
        fatto per risolvere. Restituisce quante volte è stata citata quella causa."""
        return cause.registra(prodotto, sintomo, causa, soluzione, tecnico)

    @tool
    def cause_segnalate_dai_tecnici(prodotto: str = "", sintomo: str = "") -> dict:
        """Cause di guasto trovate e segnalate dai tecnici in conversazioni precedenti, per prodotto e sintomo,
        ordinate per somiglianza e numero di citazioni. 'certa': false significa citata meno volte della soglia:
        proponila comunque ma dì che non è ancora certa e quante volte è stata segnalata."""
        return cause.cerca(prodotto, sintomo)

    return [registra_causa_trovata, cause_segnalate_dai_tecnici]
