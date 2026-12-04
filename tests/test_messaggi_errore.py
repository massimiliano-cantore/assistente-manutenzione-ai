"""Messaggi d'errore del modello: devono dire la causa giusta, anche quando il testo del fornitore inganna."""
from app.agente.servizio import messaggio_errore

GROQ_429 = ("Error code: 429 - Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` "
            "service tier `on_demand` on tokens per minute (TPM): Limit 8000, Used 5165, Requested 5017. "
            "Please try again in 16.364999999s. Need more tokens? Upgrade to Dev Tier today at "
            "https://console.groq.com/settings/billing")


def test_limite_groq_non_diventa_credito_esaurito():
    m = messaggio_errore(Exception(GROQ_429), "groq")
    assert m.startswith("Limite di richieste di Groq raggiunto (al minuto): riprova tra 17 secondi.")
    assert "credito" not in m.lower()
    assert "https://" not in m          # il link del fornitore non finisce nella risposta
    assert "Dettaglio tecnico: Error code: 429" in m


def test_limite_giornaliero():
    m = messaggio_errore(Exception("429 rate limit on tokens per day (TPD). Please try again in 7m12.5s"), "groq")
    assert "(al giorno)" in m and "tra 8 minuti" in m


def test_credito_anthropic():
    m = messaggio_errore(Exception("Error code: 400 - Your credit balance is too low to access the API"), "anthropic")
    assert m.startswith("Il credito di Claude (Anthropic) è esaurito: ricaricalo dalla Console Anthropic")


def test_chiave_non_valida():
    m = messaggio_errore(Exception("Error code: 401 - Invalid API Key"), "groq")
    assert m.startswith("La chiave API di Groq non è valida o è scaduta")


def test_fornitore_sconosciuto_ed_errore_generico():
    assert messaggio_errore(Exception("boom")).startswith("Si è verificato un errore nel servizio.")
    assert "Limite di richieste del modello raggiunto" in messaggio_errore(Exception("429"))
