"""Costruisce o aggiorna l'indice di ricerca di tutti i documenti dei prodotti.

    python -m scripts.indicizza_documenti CARTELLA_DOCUMENTI [CARTELLA_DATI_AZIENDA] [--senza-semantica]

CARTELLA_DOCUMENTI è la cartella in cui cercare (es. "Documenti condivisi", anche su un disco di rete); se si
indica anche DatiAzienda, l'indice va lì (accanto a prodotti.yaml) e gli schemi riconosciuti dallo scanner
sono marcati come schemi. Se in DatiAzienda c'è cartelle_da_indicizzare.txt, si leggono solo le
sottocartelle elencate lì (una per riga). La prima volta legge tutti i file (può richiedere parecchi minuti), poi solo
quelli nuovi o modificati. L'indice va in <DatiAzienda>\\indice_documenti.db; si consulta dalla pagina /documenti.

Dopo l'indice delle parole costruisce quello per significato (ricerca ibrida): calcola in locale, con il modello di
embedding della configurazione, un vettore per ogni pezzo di testo. La prima volta può richiedere parecchio tempo
(su CPU, circa qualche minuto ogni mille documenti), poi solo i documenti nuovi o modificati. Con --senza-semantica
si salta: la ricerca resta per parole esatte.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from app.documenti.indice import IndiceDocumenti, leggi_elenco_cartelle, schemi_da_prodotti_yaml


def main() -> None:
    argomenti = [a for a in sys.argv[1:] if not a.startswith("--")]
    semantica = "--senza-semantica" not in sys.argv
    if not argomenti:
        print(__doc__)
        sys.exit(1)
    radice = Path(argomenti[0])
    produzione = Path(argomenti[1]) if len(argomenti) > 1 else radice
    if not radice.is_dir():
        sys.exit(f"Cartella non trovata: {radice}")
    elenco = produzione / "cartelle_da_indicizzare.txt"
    (produzione / "collegamenti" / "approvati").mkdir(parents=True, exist_ok=True)   # esiste anche se vuota
    cartelle = None
    if elenco.exists():
        cartelle = leggi_elenco_cartelle(elenco, radice)
        print(f"Cartelle da indicizzare ({elenco.name}): {len(cartelle)}", flush=True)
        for c in cartelle:
            print(f"  - {c or '(tutta la cartella)'}", flush=True)
        if not cartelle:
            sys.exit(f"Nessuna cartella valida in {elenco}: i nomi devono essere sottocartelle di {radice} "
                     "(oppure scrivi il percorso completo). Controlla anche DOCUMENTI in prepara_azienda.bat.")
    inizio = time.time()
    indice = IndiceDocumenti(produzione / "indice_documenti.db", radice)
    print(f"Indicizzo {radice} ...", flush=True)
    r = indice.aggiorna(schemi_da_prodotti_yaml(produzione, radice),
                        avanzamento=lambda n: print(f"  ... {n} documenti letti", flush=True), cartelle=cartelle)
    st = indice.statistiche()
    print(f"Indice documenti: {r['documenti']} file ({st.get('istruzioni', 0)} istruzioni, {st.get('schemi', 0)} "
          f"schemi, {st.get('altri', 0)} altri); letti ora {r['indicizzati_ora']}, rimossi {r['rimossi']}, "
          f"non leggibili {r['errori']} - {time.time() - inizio:.0f} s")

    impara_tipi(indice)
    if semantica:
        indicizza_semantica(indice)


def impara_tipi(indice: IndiceDocumenti) -> None:
    """Il sistema impara da solo che tipo di documento è ogni sigla di file (Sch_, Ass_, PM...)."""
    from app.config import carica_config, carica_env
    from app.documenti.interprete import llm_interprete
    carica_env()
    llm = llm_interprete(carica_config())
    if llm is None or indice.tipi_appresi is None:
        print("Tipi di file: nessuna chiave AI, salto", flush=True)
        return
    try:
        n = indice.tipi_appresi.impara(llm, avanzamento=lambda t: print(t, flush=True))
    except Exception as e:  # noqa: BLE001 - l'indice resta valido anche senza
        print(f"Tipi di file: non riuscito ({e})", flush=True)
        return
    print(f"Tipi di file: {n} sigle nuove imparate ({len(indice.tipi_appresi.mappa)} in tutto)", flush=True)
    rapporto = Path(indice.db.execute("PRAGMA database_list").fetchone()[2]).parent / "tipi_di_file_imparati.txt"
    righe = [f"{t:<13} {f:<16} es. {', '.join(json.loads(e))}" for f, t, e in indice.tipi_appresi.elenco()]
    rapporto.write_text("Tipo di documento imparato per ogni sigla di file\n\n" + "\n".join(righe), encoding="utf-8")
    print(f"  elenco in {rapporto}", flush=True)


def indicizza_semantica(indice: IndiceDocumenti) -> None:
    from app.config import carica_config
    from app.documenti.semantica import IndiceSemantico
    from app.rag.embedder import crea_embedder
    cfg = carica_config()
    inizio = time.time()
    print(f"Ricerca per significato: modello {cfg.modello_embedding} ...", flush=True)
    embedder = crea_embedder(cfg.embedder, cfg.modello_embedding)
    if not embedder.nome.startswith("fastembed"):
        print("  modello di embedding non disponibile: salto (la ricerca resta per parole esatte)", flush=True)
        return
    r = IndiceSemantico(indice.db, embedder).aggiorna(
        avanzamento=lambda fatti, tot: print(f"  ... {fatti}/{tot} pezzi di testo", flush=True))
    print(f"Ricerca per significato: {r['documenti']} documenti aggiornati ({r['pezzi']} pezzi), "
          f"rimossi {r['rimossi']} - {time.time() - inizio:.0f} s", flush=True)


if __name__ == "__main__":
    main()
