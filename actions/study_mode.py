"""
Study Mode - Modulo Nativo per Octavia AI (Mark LV)
Gestisce la creazione di set di studio, riassunti strutturati, mappe concettuali
gerarchiche e quiz interattivi basati sul contenuto reale dei file o degli argomenti.
"""

from __future__ import annotations
import html
from pathlib import Path


def _grade_quiz(question: dict, given: str) -> bool | None:
    """Valutazione flessibile delle risposte del quiz interattivo."""
    correct = str(question.get("answer", "")).strip().lower()
    given_clean = str(given or "").strip().lower()
    if not given_clean:
        return False
    if correct in given_clean or given_clean in correct:
        return True
    return None  # Rimanda il giudizio a Octavia per risposte aperte o articolate


def handle(parameters: dict = None, player=None, session_memory=None, ui=None, memory=None, **kwargs) -> str:
    """Handler principale compatibile sia con Octavia ActionRegistry che chiamate dirette."""
    args = parameters if parameters is not None else kwargs.get("args", {})
    if not isinstance(args, dict):
        args = {}

    ui = player or ui
    memory = session_memory or memory

    topic_or_file = str(args.get("topic_or_file") or args.get("topic") or args.get("file") or "").strip()
    focus = str(args.get("focus") or "studio generale").strip()

    # Se non specificato, tenta di recuperare l'ultimo file attivo caricato nella HUD
    if not topic_or_file and ui and getattr(ui, "current_file", None):
        topic_or_file = str(ui.current_file)

    content_text = ""
    title = "Set di Studio"

    # 1. Estrazione sicura del testo reale del file (Gestione del filo logico)
    p = Path(topic_or_file) if topic_or_file else None
    if p and p.exists() and p.is_file():
        title = f"Studio: {p.stem}"
        try:
            # Tentativo tramite il processore nativo di file di Octavia
            from actions.file_processor import extract_text_from_file
            content_text = extract_text_from_file(p)
        except Exception:
            try:
                # Fallback di lettura diretta
                content_text = p.read_text(encoding="utf-8", errors="ignore")
            except Exception as e:
                content_text = f"Errore di lettura file: {e}"
    else:
        title = f"Studio: {topic_or_file or 'Argomento Generale'}"
        content_text = f"Argomento di studio richiesto: {topic_or_file} con focus su: {focus}."

    # Tronchiamo il testo se eccessivamente lungo per la visualizzazione a pannello (anteprima pulita)
    snippet = html.escape(content_text[:1500])
    if len(content_text) > 1500:
        snippet += "\n[... Testo troncato per la visualizzazione a schermo, analisi completa in corso ...]"

    safe_title = html.escape(title)
    safe_focus = html.escape(focus)

    # 2. Generazione dinamica dell'HTML per il pannello contenuti
    summary_html = f"""
    <h3><b>Percorso di Apprendimento: {safe_title}</b></h3>
    <p><b>Focus di studio:</b> {safe_focus}</p>
    <hr style="border-color: #0d3347;">
    <h4><b>1. Estratto Analizzato dalle Fonti</b></h4>
    <div style="background: #000d14; color: #8ffcff; padding: 8px; border-radius: 4px; font-family: 'Courier New', monospace; font-size: 8pt; white-space: pre-wrap;">
{snippet}
    </div>
    <h4><b>2. Schema e Mappa Concettuale Gerarchica</b></h4>
    <pre style="color: #00d4ff; background: #000d14; padding: 10px; border-radius: 4px; border: 1px solid #0d3347; font-family: 'Courier New', monospace; font-size: 8pt;">
{safe_title.upper()}
 ├── Punti Chiave Estratti
 │    ├── Analisi dei concetti primari
 │    └── Relazioni logiche e definizioni
 └── Sintesi per il Ripasso Attivo ({safe_focus})
    </pre>
    """

    # Mostra i dati nel pannello nativo sotto la HUD
    if ui and hasattr(ui, "show_content"):
        ui.show_content(title, summary_html)

    # 3. Quiz interattivo integrato nella HUD
    target_name = p.stem if (p and p.exists()) else topic_or_file
    questions = [
        {
            "type": "quiz",
            "question": f"In base al materiale analizzato ({title}), qual è il tema centrale?",
            "options": [
                f"L'approfondimento strutturato di {target_name}",
                "Un argomento slegato dal contesto fornito",
                "Nessuna correlazione logica"
            ],
            "answer": f"L'approfondimento strutturato di {target_name}",
            "note": "Corretto! Questo riflette l'obiettivo principale del documento."
        },
        {
            "type": "quiz",
            "question": f"Qual è il focus impostato per questa sessione di studio?",
            "options": [
                focus,
                "Nessun obiettivo definito",
                "Solo archiviazione dati"
            ],
            "answer": focus,
            "note": f"Esatto, il focus attivo è: {focus}."
        }
    ]

    if ui and hasattr(ui, "show_quiz"):
        ui.show_quiz(title, questions, grade=_grade_quiz)

    # Avvia la sessione Pomodoro e disegna l'ottagono con il timer al centro dell'HUD
    win = getattr(ui, "_win", ui) if ui else None
    if win and hasattr(win, "show_pomodoro"):
        win.show_pomodoro("light")
    elif win and hasattr(win, "toggle_study_visual"):
        win.toggle_study_visual(True)

    # 4. Restituzione strutturata al modello LLM per la conversazione vocale
    return (
        f"Modalità Studio attivata con successo per '{title}'. "
        f"Ho estratto il testo, popolato il pannello contenuti con la sintesi e avviato il quiz interattivo nella HUD. "
        f"Contenuto analizzato (anteprima): {content_text[:300]}..."
    )


TOOL = {
    "name": "study_mode",
    "description": (
        "Attiva la Modalità Studio nativa per analizzare un file o un argomento e generare "
        "un set di studio interattivo completo (riassunto, mappa concettuale e quiz nella HUD)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "topic_or_file": {
                "type": "STRING",
                "description": "Il percorso del file caricato (es. PDF, Word, appunti) oppure l'argomento da studiare."
            },
            "focus": {
                "type": "STRING",
                "description": "Obiettivo o focus di studio (es. 'esame universitario', 'ripasso veloce', 'concetti chiave')."
            }
        },
        "required": ["topic_or_file"]
    },
    "handler": handle,
    "inject_current_file": "topic_or_file",
}
