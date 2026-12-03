"""Capire qualsiasi domanda sui documenti con un modello piccolo (Claude Haiku): codici, tipi di documento
chiesti (anche più di uno, anche tipi nuovi come "dichiarazione di conformità" o "foto") e le parole con cui
quei documenti compaiono nei nomi dei file dell'azienda. Le regole fisse restano come riserva (senza chiave
o se il modello non risponde) e per i codici, che le regole riconoscono con certezza.
Costo: circa 0,1 centesimi a domanda; le risposte si ricordano in cache, la stessa domanda non si ripaga."""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from pathlib import Path

log = logging.getLogger(__name__)
NOTI = ("istruzioni", "circuiti", "collegamenti", "montaggio", "firmware")

PROMPT = """Sei il motore di ricerca dei documenti tecnici di un'azienda di elettronica e serrature.
Domanda del tecnico: «{domanda}»

Parole più frequenti nei nomi dei file e delle cartelle dell'azienda (sigle comprese):
{vocabolario}

Rispondi SOLO con un oggetto JSON:
{{"codici": ["codici articolo o sigle con cifre citati, es. 71010A, 3560035"],
  "parole": ["altre parole utili per trovare i documenti (nomi di prodotto, componenti), non i tipi"],
  "tipi": [{{"tipo": "uno tra {noti} oppure un nome breve nuovo (es. 'dichiarazione di conformità', 'foto',
            'distinta base', 'certificato')",
            "parole_nome": ["parole o sigle con cui questo tipo compare nei nomi dei file, anche abbreviate e in
                            inglese, prese preferibilmente dal vocabolario sopra"],
            "parole_testo": ["frasi che si leggono dentro questi documenti"]}}]}}
Significato dei tipi noti: istruzioni = manuali, istruzioni d'uso/installazione/montaggio per il cliente;
circuiti = schema elettrico della scheda (Altium, SCH); collegamenti = schema di collegamento/cablaggio tra
prodotti; montaggio = piano di montaggio della scheda (disposizione componenti, serigrafia, assembly);
firmware = file di programmazione. "Schema di montaggio" o "piano di montaggio" è montaggio, non istruzioni.
La domanda può contenere errori di battitura (es. "montggio"): correggili e non mettere in "parole" i nomi
dei tipi di documento (montaggio, schema, circuito, istruzioni...).
Metti UNA voce in "tipi" per OGNI tipo di documento chiesto: "il circuito elettrico e lo schema di montaggio"
sono due voci (circuiti e montaggio). Se la domanda non chiede un tipo preciso, "tipi" è vuoto."""


class InterpreteDomande:
    def __init__(self, llm, cartella_cache: Path, indice=None):
        self.llm, self.indice = llm, indice
        self.file = Path(cartella_cache) / "cache_domande.json"
        try:
            self.cache = json.loads(self.file.read_text(encoding="utf-8")) if self.file.exists() else {}
        except (OSError, ValueError):
            self.cache = {}
        self._vocabolario = None

    def vocabolario(self) -> str:
        if self._vocabolario is None:
            conta = Counter()
            if self.indice is not None:
                for (perc,) in self.indice.db.execute("SELECT percorso FROM meta"):
                    for w in re.findall(r"[a-zà-ù]{2,}", perc.lower()):
                        conta[w] += 1
            self._vocabolario = ", ".join(w for w, _ in conta.most_common(250))
        return self._vocabolario

    def __call__(self, domanda: str, regole: dict) -> dict:
        chiave = "v3 " + " ".join(domanda.lower().split())     # v2: cambiato il prompt, le vecchie si rifanno
        if chiave not in self.cache:
            risposta = self.llm.invoke(PROMPT.format(domanda=domanda, vocabolario=self.vocabolario(),
                                                     noti=", ".join(NOTI)))
            testo = risposta.content if isinstance(risposta.content, str) else "".join(
                b.get("text", "") for b in risposta.content if isinstance(b, dict))
            m = re.search(r"\{.*\}", testo, re.S)
            self.cache[chiave] = json.loads(m.group(0), strict=False) if m else {}
            try:
                self.file.write_text(json.dumps(self.cache, ensure_ascii=False, indent=0), encoding="utf-8")
            except OSError:
                pass
        g = self.cache[chiave]
        codici = list(dict.fromkeys(regole["codici"] + [str(c).upper() for c in g.get("codici", [])
                                                         if re.search(r"\d", str(c))]))
        tipi, parole_tipo = [], {}
        for t in g.get("tipi", []) or []:
            nome = str(t.get("tipo", "")).strip().lower()
            if not nome:
                continue
            nome = nome if nome in NOTI else "altro:" + nome
            tipi.append(nome)
            parole_tipo[nome] = {"nome": [str(p).lower() for p in t.get("parole_nome", []) if str(p).strip()],
                                 "testo": [str(p).lower() for p in t.get("parole_testo", []) if str(p).strip()]}
        parole = [str(p).lower() for p in g.get("parole", []) if str(p).strip()
                  and str(p).upper() not in codici]
        tipi = list(dict.fromkeys(tipi)) or regole["tipi"]
        return {"codici": codici, "parole": parole or regole["parole"], "tipo": tipi[0] if tipi else None,
                "tipi": tipi, "parole_tipo": parole_tipo, "capita_da": "ai"}


def llm_interprete(cfg):
    """Modello piccolo e veloce per capire le domande (Haiku con Anthropic)."""
    if cfg.provider != "anthropic" or not cfg.api_key:
        return None
    from langchain_anthropic import ChatAnthropic
    return ChatAnthropic(model="claude-haiku-5-5", api_key=cfg.api_key, max_tokens=800, timeout=20, max_retries=1)
