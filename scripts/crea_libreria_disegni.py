"""Costruisce la libreria dei disegni dei prodotti dagli schemi di connessione .odg (LibreOffice Draw).

    python -m scripts.crea_libreria_disegni "Z:\\Documenti\\Schemi_tecnici" C:\\percorso\\DatiAzienda

Si possono indicare più cartelle di schemi; l'ultima è sempre DatiAzienda. Risultato in
DatiAzienda\\collegamenti\\libreria\\ (libreria.json + img\\): lo usa la creazione degli schemi di collegamento.
"""
from __future__ import annotations

import sys
from pathlib import Path

from app.collegamenti.libreria import costruisci


def main() -> None:
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    *cartelle, dati = sys.argv[1:]
    r = costruisci([Path(c) for c in cartelle], Path(dati) / "collegamenti" / "libreria")
    print(f"LIBRERIA DISEGNI: {r['schemi_letti']} schemi letti, {r['disegni']} disegni, {r['con_codice']} con "
          f"codice articolo, {r['con_morsetti']} con i punti dei morsetti")


if __name__ == "__main__":
    main()
