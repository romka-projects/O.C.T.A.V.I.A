"""
Octavia AI - Startup Manager (Mark LV)
Gestione delle frasi di attivazione e dei saluti in stile JARVIS all'avvio del sistema.
"""
import random
import datetime
from core.http_client import init_http_clients


class OctaviaStartupManager:
    def __init__(self):
        # Inizializza i connection pool persistenti per abbattere i tempi di handshake di rete
        try:
            init_http_clients()
        except Exception:
            pass
        # Frasi di attivazione concise e naturali (senza formule ripetitive "sistemi online")
        self.startup_phrases = [
            "Eccomi, Romano. Da cosa partiamo oggi?",
            "Pronta ad aiutarti, Romano.",
            "Connessa e operativa. Dimmi pure di cosa hai bisogno.",
            "Sessione attiva. Su cosa lavoriamo adesso?",
            "Tutto pronto, Romano. Sono in ascolto.",
        ]

    def get_random_phrase(self) -> str:
        """Restituisce una frase pulita adatta alla sintesi vocale."""
        return random.choice(self.startup_phrases)

    def generate_startup_response(self, phrase: str = None) -> str:
        """Genera un saluto iniziale unico e variato in stile JARVIS con timestamp."""
        greeting = phrase or random.choice(self.startup_phrases)
        timestamp = datetime.datetime.now().strftime("%H:%M")
        
        # Restituisce il messaggio pulito senza ripetizioni superflue
        return f"[{timestamp}] {greeting}"


# Esempio di utilizzo all'avvio:
if __name__ == "__main__":
    manager = OctaviaStartupManager()
    print(manager.generate_startup_response())
