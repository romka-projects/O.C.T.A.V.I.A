"""
Core - Modulo Studio Biologia
Gestisce in modo nativo i quiz, le spiegazioni in stile Feynman e gli schemi per la biologia.
"""

from __future__ import annotations


class StudyBiologiaManager:
    def __init__(self, ui=None):
        self.ui = ui

    def process_command(self, azione: str, argomento: str) -> str:
        """Elabora i comandi di studio della biologia e aziona l'interfaccia grafica."""
        azione = (azione or "").lower().strip()
        argomento = (argomento or "").strip()

        if azione == "quiz":
            if self.ui and hasattr(self.ui, "show_quiz"):
                # Esempio di quiz strutturato sulla biologia
                questions = [
                    {
                        "question": f"Qual è il meccanismo chiave associato a {argomento}?",
                        "options": [
                            "Trascrizione e controllo dell'espressione genica",
                            "Fosforilazione ossidativa e produzione di ATP",
                            "Duplicazione del DNA e correzione di bozze (proofreading)",
                            "Modificazione post-traduzionale e targeting proteico",
                        ],
                        "answer": "Trascrizione e controllo dell'espressione genica",
                        "note": f"Approfondimento: {argomento} riveste un ruolo cruciale nei flussi informativi cellulari.",
                    },
                    {
                        "question": f"Dove si svolge principalmente la regolazione di {argomento}?",
                        "options": [
                            "Nel nucleo / citoplasma",
                            "All'interno della matrice mitocondriale",
                            "Sulla membrana tilacoidale",
                            "Nel lume del reticolo endoplasmatico",
                        ],
                        "answer": "Nel nucleo / citoplasma",
                        "note": "La compartimentazione cellulare è essenziale per questi processi.",
                    },
                ]

                def grade_fn(q, given):
                    return given.strip().lower() == q["answer"].strip().lower()

                self.ui.show_quiz(f"Ripasso di Biologia: {argomento}", questions, grade=grade_fn)
                return f"Quiz interattivo avviato per l'argomento: {argomento}."
            return "Interfaccia UI non disponibile per i quiz."

        elif azione == "feynman":
            spiegazione = (
                f"### Spiegazione Semplificata (Tecnica di Feynman): {argomento}\n\n"
                f"Mettiamo da parte i termini complessi e vediamo come funziona {argomento} passo dopo passo:\n"
                f"1. **Il Punto di Partenza:** Immagina una molecola che funge da istruzione o da chiave.\n"
                f"2. **L'Azione:** Intervengono enzimi specifici che leggono o modificano la struttura.\n"
                f"3. **Il Risultato Biologico:** La cellula ottiene il prodotto o l'energia di cui ha bisogno per vivere.\n\n"
                f"*Vuoi scendere più nel dettaglio molecolare o biochimico di questo processo?*"
            )
            if self.ui and hasattr(self.ui, "show_content"):
                self.ui.show_content(f"Feynman: {argomento}", spiegazione)
            return f"Spiegazione stile Feynman aperta nel pannello per: {argomento}."

        elif azione == "schema":
            schema = (
                f"### Schema Sinottico: {argomento}\n\n"
                f"• **Contesto Cellulare:** Localizzazione e condizioni d'attivazione.\n"
                f"• **Componenti Chiave:** Enzimi, cofattori, acidi nucleici o substrati.\n"
                f"• **Fasi Sequenziali:**\n"
                f"  1. Riconoscimento e legame\n"
                f"  2. Transizione catalitica / operativa\n"
                f"  3. Distacco del prodotto e regolazione\n"
            )
            if self.ui and hasattr(self.ui, "show_content"):
                self.ui.show_content(f"Schema: {argomento}", schema)
            return f"Schema strutturato generato per: {argomento}."

        return "Azione di studio non riconosciuta. Usa 'quiz', 'feynman' o 'schema'."
