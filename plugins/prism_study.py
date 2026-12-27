"""Plugin P.R.I.S.M. per Octavia.
Consente ad Octavia di gestire lo studio universitario, calcolare il progresso degli esami,
conteggiare i CFU e tracciare i compiti di studio giornalieri interfacciandosi con il database esami.db.
"""

import re
import sqlite3
import subprocess
import sys
import threading
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from core.spaced_repetition import ReviewItem, SpacedRepetitionEngine, get_srs_engine

# Percorso del database SQLite di P.R.I.S.M.
PRISM_DIR = Path.home() / "Desktop" / "P.R.I.S.M.Personal Recorder & Information Study Manager"
DB_PATH = PRISM_DIR / "esami.db"

PLUGIN = {
    "name": "prism_study",
    "description": (
        "Gestisce e consulta il piano di studi universitario, gli esami, i crediti (CFU) e i compiti/task di studio "
        "collegandosi a P.R.I.S.M. (Personal Recorder & Information Study Manager). "
        "Usa questo strumento quando l'utente chiede: quanti esami o CFU gli mancano, come va il progresso accademico, "
        "quali esami ci sono in programma e le date degli appelli, cosa deve studiare oggi, di "
        "vedere, mostrare o aprire la grafica del percorso esami e dei CFU, consultare e interagire con la tabella degli esami "
        "(per modificare date appelli, attivare/disattivare previsioni o verbalizzare esami superati), "
        "o confrontare le differenze tra lo stato reale, le previsioni degli appelli e il piano di studi completo al 100% "
        "('mostrami la tabella degli esami', 'apri la tabella esami per interagire', 'mostrami la grafica', 'fammi vedere la grafica degli esami e dei CFU', "
        "'mostra le differenze con le previsioni', 'confronta il piano di studi con le previsioni', 'apri il grafico delle previsioni'), "
        "oppure quando chiede di aggiungere un compito di studio, segnare un task completato, registrare un esame superato, "
        "essere interrogato oralmente o ripassare gli argomenti in scadenza SM-2 ('interrogami', 'fammi un'interrogazione', 'ripassiamo'), "
        "o importare un documento (.pdf, .txt, .md) per generare un pacchetto di studio Prism Study."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "L'azione da compiere in P.R.I.S.M.: "
                    "'show_charts' (apre la grafica con l'andamento visivo di esami e CFU, oppure apre la tabella interattiva degli esami su richiesta dell'utente quando chiede 'tabella', 'tabella esami', 'grafica', 'previsioni' o 'confronto'), "
                    "'get_progress' (riepilogo vocale complessivo esami, CFU e compiti odierni), "
                    "'get_exams' (elenco esami in programma con date e countdown giorni), "
                    "'get_today_tasks' (elenco compiti di studio previsti per oggi), "
                    "'get_all_tasks' (elenco di tutti i compiti non ancora completati), "
                    "'add_task' (aggiunge un compito di studio con titolo, materia e data), "
                    "'complete_task' (segna come completato un compito svolto), "
                    "'add_exam_date' (imposta o aggiunge una data di appello per un esame), "
                    "'complete_exam' (registra un esame come superato con successo), "
                    "'vocal_exam' (avvia o prosegue l'Interrogazione Vocale pescando gli argomenti in scadenza SM-2), "
                    "'evaluate_answer' (valuta la risposta dell'utente all'interrogazione orale, fornisce correzioni precise e aggiorna l'intervallo SM-2), "
                    "'due_reviews' (elenca gli argomenti/flashcard in scadenza oggi nello schedulatore SM-2), "
                    "'generate_package' (estrae testo da .pdf, .txt o .md e genera un pacchetto JSON completo per Prism Study)."
                ),
            },
            "chart_type": {
                "type": "STRING",
                "description": (
                    "Opzionale per l'azione 'show_charts': 'all' (mostra l'intera grafica per esami e CFU, predefinito), "
                    "'table' (apre direttamente la scheda con la tabella interattiva degli esami), "
                    "'exams' (mostra solo la grafica del percorso esami), "
                    "'cfu' (mostra solo la grafica del progresso CFU)."
                ),
            },
            "view_mode": {
                "type": "STRING",
                "description": (
                    "Opzionale per 'show_charts': 'comparison' (mostra ed evidenzia visivamente le differenze tra stato reale, previsioni e piano completo al 100%, predefinito se si chiedono differenze o confronti), "
                    "'forecast' (mostra la proiezione con le previsioni incluse), "
                    "'actual' (mostra solo lo stato reale certificato degli esami superati)."
                ),
            },
            "title": {
                "type": "STRING",
                "description": "Descrizione o titolo del compito di studio (es. 'Ripassare ciclo di Krebs', 'Esercizi di genetica').",
            },
            "subject": {
                "type": "STRING",
                "description": "Materia universitaria di riferimento (es. 'Biochimica', 'Genetica', 'Microbiologia', 'Igiene', ecc.).",
            },
            "date": {
                "type": "STRING",
                "description": "Data di scadenza o data dell'esame in formato GG-MM-AAAA (es. '18-10-2026'), oppure 'oggi', 'domani'.",
            },
            "task_id": {
                "type": "INTEGER",
                "description": "ID numerico del compito se specificato direttamente dall'utente.",
            },
            "source_path": {
                "type": "STRING",
                "description": "Percorso del file (.pdf, .txt, .md) da cui generare un pacchetto di studio Prism Study.",
            },
            "user_answer": {
                "type": "STRING",
                "description": "Risposta fornita dall'utente durante l'Interrogazione Vocale da valutare.",
            },
            "topic_id": {
                "type": "STRING",
                "description": "ID opzionale dell'argomento SM-2 da valutare (se omesso usa l'ultima domanda posta).",
            },
            "quality": {
                "type": "INTEGER",
                "description": "Voto opzionale SM-2 da 0 a 5 se già determinato esplicitamente.",
            },
        },
        "required": ["action"],
    },
}


# ── Modalità "Interrogazione Vocale" (SM-2 Oral Exam Engine) ─────────────────

_EXAM_LOCK = threading.RLock()
_ACTIVE_EXAM_ITEM: Optional[ReviewItem] = None

_IT_STOPWORDS = frozenset(
    {
        "il", "lo", "la", "i", "gli", "le", "un", "uno", "una", "di", "del", "dello",
        "della", "dei", "degli", "delle", "a", "al", "alla", "da", "dal", "dalla",
        "in", "nel", "nella", "con", "su", "sul", "sulla", "per", "tra", "fra", "che",
        "non", "ma", "ed", "e", "o", "si", "no", "come", "dove", "quando", "sono",
        "ha", "hanno", "essere", "avere", "questo", "questa", "quello", "quella",
        "piu", "meno", "molto", "anche", "solo", "tramite", "attraverso", "livello",
    }
)


def _normalize_exam_tokens(text: str) -> list[str]:
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", (text or "").lower())
        if not unicodedata.combining(ch)
    )
    raw = re.findall(r"[a-z0-9]+", folded)
    return [t for t in raw if len(t) >= 3 and t not in _IT_STOPWORDS]


def _score_answer_locally(user_answer: str, expected_answer: str) -> tuple[int, list[str], list[str]]:
    """
    Valuta oggettivamente la copertura concettuale della risposta dell'utente rispetto
    alla risposta attesa, restituendo `(quality_0_to_5, matched_terms, missing_terms)`.
    """
    ans_clean = (user_answer or "").strip()
    if not ans_clean:
        expected_terms = list(dict.fromkeys(_normalize_exam_tokens(expected_answer)))
        return 0, [], expected_terms[:6]

    exp_tokens = list(dict.fromkeys(_normalize_exam_tokens(expected_answer)))
    usr_tokens = set(_normalize_exam_tokens(ans_clean))

    if not exp_tokens:
        return (4 if len(ans_clean) >= 15 else 2), [], []

    matched: list[str] = []
    missing: list[str] = []
    for term in exp_tokens:
        stem = term[:5] if len(term) >= 6 else term
        if term in usr_tokens or any(u.startswith(stem) or term.startswith(u[:5]) for u in usr_tokens if len(u) >= 4):
            matched.append(term)
        else:
            missing.append(term)

    coverage = len(matched) / float(len(exp_tokens))
    if coverage >= 0.85:
        quality = 5
    elif coverage >= 0.65:
        quality = 4
    elif coverage >= 0.45:
        quality = 3
    elif coverage >= 0.25:
        quality = 2
    elif coverage >= 0.10:
        quality = 1
    else:
        quality = 0

    return quality, matched, missing[:6]


def start_vocal_exam(
    subject: str = "",
    *,
    player=None,
    srs_engine: Optional[SpacedRepetitionEngine] = None,
) -> dict[str, Any]:
    """
    Pesca l'argomento più urgente in scadenza dall'engine SM-2 e formula una domanda
    d'esame in stile orale universitario.
    """
    global _ACTIVE_EXAM_ITEM
    engine = srs_engine or get_srs_engine()
    due = engine.get_due_topics(subject=subject or None)

    if not due:
        stats = engine.get_stats()
        nxt = stats.get("next_upcoming_date")
        if stats["total_topics"] == 0:
            msg = (
                "Non hai ancora argomenti caricati nel sistema di ripasso SM-2. "
                "Importa un PDF, TXT o file Markdown con generate_study_package per iniziare l'interrogazione."
            )
        else:
            nxt_txt = f" Il prossimo ripasso è programmato per il {nxt}." if nxt else ""
            msg = (
                f"Ottimo lavoro! Oggi non hai argomenti in scadenza tra i {stats['total_topics']} "
                f"tracciati in SM-2.{nxt_txt}"
            )
        if player and hasattr(player, "write_log"):
            player.write_log(f"OCTAVIA [Interrogazione]: {msg}")
        return {"status": "no_due", "spoken_prompt": msg, "due_count": 0}

    item = due[0]
    with _EXAM_LOCK:
        _ACTIVE_EXAM_ITEM = item

    spoken = (
        f"Iniziamo l'interrogazione orale ({len(due)} argomenti in scadenza oggi). "
        f"Materia: {item.subject} — {item.title}. "
        f"Domanda d'esame: {item.question} "
        "Esponi la tua risposta con chiarezza e precisione terminologica."
    )
    if player and hasattr(player, "write_log"):
        player.write_log(f"OCTAVIA [Interrogazione | {item.title}]: {item.question}")

    return {
        "status": "question_ready",
        "topic_id": item.topic_id,
        "title": item.title,
        "subject": item.subject,
        "question": item.question,
        "due_count": len(due),
        "spoken_prompt": spoken,
    }


def evaluate_vocal_exam_answer(
    user_answer: str,
    *,
    topic_id: str = "",
    quality: Optional[int] = None,
    player=None,
    srs_engine: Optional[SpacedRepetitionEngine] = None,
) -> dict[str, Any]:
    """
    Valuta la risposta dell'utente durante l'Interrogazione Vocale, fornisce correzioni
    precise rispetto alla soluzione di riferimento e aggiorna automaticamente SM-2.
    """
    global _ACTIVE_EXAM_ITEM
    engine = srs_engine or get_srs_engine()

    item: Optional[ReviewItem] = None
    if topic_id:
        item = engine.get_topic(topic_id)
    if item is None:
        with _EXAM_LOCK:
            item = _ACTIVE_EXAM_ITEM

    if item is None:
        msg = "Non c'è nessuna domanda attiva in corso. Dimmi 'interrogami' per iniziare una nuova interrogazione."
        return {"status": "no_active_question", "feedback": msg}

    computed_q, _matched, missing = _score_answer_locally(user_answer, item.answer)
    final_q = int(quality) if quality is not None else computed_q
    final_q = max(0, min(5, final_q))

    updated = engine.record_review(item.topic_id, final_q)

    with _EXAM_LOCK:
        if _ACTIVE_EXAM_ITEM and _ACTIVE_EXAM_ITEM.topic_id == item.topic_id:
            _ACTIVE_EXAM_ITEM = None

    verdict_map = {
        5: "Risposta eccellente (5/5): padronanza piena e precisa.",
        4: "Buona risposta (4/5): i concetti principali ci sono.",
        3: "Risposta sufficiente (3/5): corretta nelle basi ma perfezionabile.",
        2: "Risposta incompleta (2/5): mancano elementi essenziali.",
        1: "Risposta carente (1/5): serve un ripasso mirato dell'argomento.",
        0: "Nessuna risposta valida (0/5): rivediamo subito questo concetto.",
    }
    correction_parts = [verdict_map[final_q]]
    if final_q < 5:
        if missing:
            correction_parts.append(f"Concetti chiave da integrare: {', '.join(missing)}.")
        correction_parts.append(f"Risposta di riferimento: {item.answer}")
    correction_parts.append(
        f"Ripasso SM-2 aggiornato: prossimo controllo tra {updated.interval_days} "
        f"{'giorno' if updated.interval_days == 1 else 'giorni'} ({updated.next_review_date}, EF={updated.ease_factor:.2f})."
    )
    feedback = " ".join(correction_parts)

    if player and hasattr(player, "write_log"):
        player.write_log(f"OCTAVIA [Valutazione {final_q}/5]: {feedback}")

    return {
        "status": "evaluated",
        "topic_id": updated.topic_id,
        "quality": final_q,
        "ease_factor": updated.ease_factor,
        "interval_days": updated.interval_days,
        "repetitions": updated.repetitions,
        "next_review_date": updated.next_review_date,
        "feedback": feedback,
    }


def run_vocal_exam_command(
    parameters: dict,
    *,
    player=None,
    srs_engine: Optional[SpacedRepetitionEngine] = None,
) -> str:
    """Entry-point unificato per i comandi vocali/tool di Interrogazione Vocale e SM-2."""
    params = parameters or {}
    action = str(params.get("action") or "start").strip().lower()
    subject = str(params.get("subject") or "").strip()
    user_answer = str(params.get("user_answer") or "").strip()
    topic_id = str(params.get("topic_id") or "").strip()
    quality = params.get("quality")
    if quality is not None:
        try:
            quality = int(quality)
        except (TypeError, ValueError):
            quality = None

    engine = srs_engine or get_srs_engine()

    if action in ("evaluate_answer", "valuta_risposta", "answer", "valuta"):
        res = evaluate_vocal_exam_answer(
            user_answer=user_answer,
            topic_id=topic_id,
            quality=quality,
            player=player,
            srs_engine=engine,
        )
        return res["feedback"]

    if action in ("due_reviews", "argomenti_scadenza", "status"):
        due = engine.get_due_topics(subject=subject or None)
        if not due:
            stats = engine.get_stats()
            return (
                f"Nessun argomento in scadenza oggi su {stats['total_topics']} tracciati. "
                f"Prossimo ripasso: {stats.get('next_upcoming_date') or 'non pianificato'}."
            )
        preview = "; ".join(f"{i.title}: {i.question[:80]}" for i in due[:5])
        return f"Hai {len(due)} argomenti in scadenza oggi in SM-2. Esempi: {preview}."

    res = start_vocal_exam(subject=subject, player=player, srs_engine=engine)
    return res["spoken_prompt"]


def _get_connection():
    """Apre una connessione al database SQLite di P.R.I.S.M. con timeout per concorrenza sicura."""
    return sqlite3.connect(str(DB_PATH), timeout=10.0)


def _parse_natural_date(date_str: str) -> str:
    """Converte espressioni naturali come 'oggi', 'domani' o stringhe data nel formato standard DD-MM-YYYY."""
    raw = (date_str or "").strip().lower()
    today = date.today()

    if not raw or raw in ("oggi", "today"):
        return today.strftime("%d-%m-%Y")
    if raw in ("domani", "tomorrow"):
        return (today + timedelta(days=1)).strftime("%d-%m-%Y")
    if raw in ("dopodomani", "tra due giorni"):
        return (today + timedelta(days=2)).strftime("%d-%m-%Y")

    # Parsing formati comuni
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            d = datetime.strptime(raw, fmt).date()
            return d.strftime("%d-%m-%Y")
        except ValueError:
            pass

    return raw


def run(parameters: dict, player=None, session_memory=None) -> str:
    """Esegue l'operazione richiesta su P.R.I.S.M. e restituisce una risposta naturale da pronunciare."""
    action = parameters.get("action", "get_progress").strip().lower()
    title = parameters.get("title", "").strip()
    subject = parameters.get("subject", "").strip()
    raw_date = parameters.get("date", "").strip()
    task_id = parameters.get("task_id")

    # ── Azioni locali SM-2 / Interrogazione Vocale / Import documenti (.pdf/.txt/.md) ──
    if action in ("vocal_exam", "interrogazione", "ripasso", "evaluate_answer", "valuta_risposta", "due_reviews", "argomenti_scadenza"):
        return run_vocal_exam_command(parameters, player=player)

    if action in ("generate_package", "import_document", "genera_pacchetto"):
        from actions.generate_study_package import handler as gen_handler

        return gen_handler(
            {
                "source_path": parameters.get("source_path") or "",
                "topic_description": title or parameters.get("topic_description") or "",
                "subject": subject or "Universita",
            },
            player=player,
        )

    if not DB_PATH.exists():
        return "Non riesco a trovare il database di P.R.I.S.M. sul Desktop. Verifica che il file esami.db sia presente."

    try:
        conn = _get_connection()
        cur = conn.cursor()

        # -------------------------------------------------------------
        # 0. GRAFICA E TABELLA ESAMI (Interattiva con Previsioni)
        # -------------------------------------------------------------
        if action in ("show_charts", "show_chart", "show_table", "table", "tabella", "tabella_esami", "grafica", "grafiche", "grafici", "grafico", "confronto", "differenze", "charts", "chart", "ciambelle", "ciambella"):
            raw_chart_type = str(parameters.get("chart_type") or "all").strip().lower()
            raw_mode = str(parameters.get("view_mode") or "").strip().lower()

            if any(k in action for k in ("table", "tabella")) or any(k in raw_chart_type for k in ("table", "tabella")) or any(k in raw_mode for k in ("table", "tabella")):
                chart_type = "table"
            elif any(k in raw_chart_type for k in ("esami", "esame", "exam")):
                chart_type = "exams"
            elif any(k in raw_chart_type for k in ("cfu", "crediti", "credito")):
                chart_type = "cfu"
            else:
                chart_type = "all"

            if raw_mode in ("actual", "reale", "attuale"):
                view_mode = "actual"
            elif raw_mode in ("forecast", "previsioni", "previsione"):
                view_mode = "forecast"
            else:
                view_mode = "comparison"

            viewer_script = Path(__file__).parent / "_prism_chart_viewer.py"
            if not viewer_script.exists():
                conn.close()
                return "Non riesco a trovare lo script del visualizzatore grafico _prism_chart_viewer.py."

            # Avvio processo visualizzatore grafico PySide6 in background non bloccante
            creationflags = 0
            if sys.platform == "win32":
                creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

            try:
                subprocess.Popen(
                    [sys.executable, str(viewer_script), chart_type, view_mode],
                    creationflags=creationflags,
                    close_fds=True if sys.platform != "win32" else False,
                )
            except Exception as e:
                conn.close()
                return f"Si è verificato un errore nell'apertura della finestra grafica: {e}"

            # Recupero dati per il messaggio vocale di Octavia
            cur.execute("SELECT COUNT(DISTINCT nome) FROM esami WHERE fatto = 1")
            esami_superati = cur.fetchone()[0]

            cur.execute("SELECT nome_piano, SUM(cfu), COUNT(DISTINCT materia) FROM piani_studi GROUP BY nome_piano LIMIT 1")
            piano_row = cur.fetchone()
            plan_name = piano_row[0] if piano_row else "Triennale"
            totale_esami = piano_row[2] if piano_row else 25

            # Totale CFU (materie + extra)
            sub_cfu_tot = piano_row[1] if piano_row else 171
            cur.execute("SELECT COALESCE(SUM(cfu), 0) FROM attivita_extra WHERE nome_piano = ?", (plan_name,))
            extra_tot = cur.fetchone()[0]
            totale_cfu = sub_cfu_tot + extra_tot

            cur.execute("""
                SELECT COALESCE(SUM(cfu), 0) FROM piani_studi
                WHERE nome_piano = ? AND materia IN (SELECT DISTINCT nome FROM esami WHERE fatto = 1)
            """, (plan_name,))
            cfu_fatti = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*) FROM esami_previsione WHERE nome NOT IN (SELECT nome FROM esami WHERE fatto = 1)")
            esami_previsione = cur.fetchone()[0]

            # Calcolo CFU delle Previsioni
            forecast_sub_query = "SELECT nome FROM esami_previsione WHERE nome NOT IN (SELECT DISTINCT nome FROM esami WHERE fatto = 1)"
            cur.execute(f"SELECT COALESCE(SUM(cfu), 0) FROM piani_studi WHERE nome_piano = ? AND materia IN ({forecast_sub_query})", (plan_name,))
            s_prev_cfu = cur.fetchone()[0]
            cur.execute(f"SELECT COALESCE(SUM(cfu), 0) FROM attivita_extra WHERE nome_piano = ? AND nome IN ({forecast_sub_query})", (plan_name,))
            e_prev_cfu = cur.fetchone()[0]
            forecast_cfu = s_prev_cfu + e_prev_cfu

            conn.close()

            planned_exams = min(esami_superati + esami_previsione, totale_esami)
            remaining_exams = max(0, totale_esami - planned_exams)
            planned_cfu = min(cfu_fatti + forecast_cfu, totale_cfu)
            remaining_cfu = max(0, totale_cfu - planned_cfu)

            ex_pct = round((esami_superati / totale_esami * 100.0), 1) if totale_esami else 0
            ex_plan_pct = round((planned_exams / totale_esami * 100.0), 1) if totale_esami else 0
            cfu_pct = round((cfu_fatti / totale_cfu * 100.0), 1) if totale_cfu else 0
            cfu_plan_pct = round((planned_cfu / totale_cfu * 100.0), 1) if totale_cfu else 0

            if chart_type == "table":
                msg = (
                    f"Ho aperto su schermo la tabella interattiva degli esami di P.R.I.S.M. "
                    f"Attualmente hai {esami_superati} esami superati su {totale_esami} ({ex_pct}%) e {esami_previsione} esami in previsione. "
                    f"Puoi modificare le date degli appelli, attivare le previsioni e verbalizzare gli esami superati direttamente dai pulsanti nella tabella."
                )
            elif view_mode == "comparison":
                if chart_type == "exams":
                    msg = (
                        f"Ho aperto la grafica con il confronto esami: "
                        f"attualmente hai superato {esami_superati}/{totale_esami} esami ({ex_pct}%). "
                        f"Con i {esami_previsione} appelli in previsione salirai a {planned_exams}/{totale_esami} ({ex_plan_pct}%), "
                        f"un incremento di +{esami_previsione} esami, lasciando solo {remaining_exams} esami per completare il 100% del piano."
                    )
                elif chart_type == "cfu":
                    msg = (
                        f"Ho aperto la grafica con il confronto crediti: "
                        f"sei a {cfu_fatti}/{totale_cfu} CFU ({cfu_pct}%). "
                        f"Con le previsioni aggiungerai +{forecast_cfu} CFU salendo a {planned_cfu}/{totale_cfu} ({cfu_plan_pct}%), "
                        f"a soli {remaining_cfu} crediti dal completamento finale del piano."
                    )
                else:
                    msg = (
                        f"Ho aperto su schermo la grafica con il confronto tra stato attuale, previsioni e piano completo: "
                        f"per gli esami sei a {esami_superati}/{totale_esami} ({ex_pct}%) e con le previsioni sali a {planned_exams} "
                        f"(+{esami_previsione} esami, mancano {remaining_exams} al 100%); "
                        f"per i CFU sei a {cfu_fatti}/{totale_cfu} ({cfu_pct}%) e con le previsioni raggiungi {planned_cfu} "
                        f"(+{forecast_cfu} CFU, mancano {remaining_cfu} al traguardo)."
                    )
            elif view_mode == "forecast":
                msg = (
                    f"Ho aperto su schermo la grafica con la proiezione delle previsioni: "
                    f"superando i {esami_previsione} esami pianificati raggiungerai {planned_exams}/{totale_esami} esami ({ex_plan_pct}%) "
                    f"e {planned_cfu}/{totale_cfu} CFU ({cfu_plan_pct}%)."
                )
            else:
                msg = (
                    f"Ho aperto su schermo la grafica con lo stato attuale certificato: "
                    f"hai superato {esami_superati}/{totale_esami} esami ({ex_pct}%) "
                    f"e totalizzato {cfu_fatti}/{totale_cfu} CFU ({cfu_pct}%)."
                )

            if player:
                player.write_log(f"OCTAVIA [P.R.I.S.M.]: {msg}")
            return msg

        # -------------------------------------------------------------
        # 1. RIEPILOGO COMPLESSIVO PROGRESSO STUDIO (Esami, CFU, Task)
        # -------------------------------------------------------------
        elif action == "get_progress":
            # Esami superati
            cur.execute("SELECT COUNT(DISTINCT nome) FROM esami WHERE fatto = 1")
            esami_superati = cur.fetchone()[0]

            # Piano di studi
            cur.execute("SELECT nome_piano, SUM(cfu), COUNT(*) FROM piani_studi GROUP BY nome_piano LIMIT 1")
            piano_row = cur.fetchone()
            plan_name = piano_row[0] if piano_row else "Triennale"
            totale_cfu = piano_row[1] if piano_row else 180
            totale_esami = piano_row[2] if piano_row else 25

            # CFU acquisiti
            cur.execute("""
                SELECT COALESCE(SUM(cfu), 0) FROM piani_studi
                WHERE nome_piano = ? AND materia IN (SELECT nome FROM esami WHERE fatto = 1)
            """, (plan_name,))
            cfu_fatti = cur.fetchone()[0]

            # Esami in programma (fatto = 0)
            cur.execute("""
                SELECT COUNT(DISTINCT nome) FROM esami
                WHERE fatto = 0 AND nome NOT IN (SELECT nome FROM esami WHERE fatto = 1)
            """)
            esami_in_attesa = cur.fetchone()[0]

            # Task per oggi
            today_str = date.today().strftime("%d-%m-%Y")
            cur.execute("SELECT COUNT(*) FROM tasks WHERE scadenza = ? AND completato = 0", (today_str,))
            task_oggi_da_fare = cur.fetchone()[0]

            cfu_mancanti = max(0, totale_cfu - cfu_fatti)
            msg = (
                f"Ecco il punto della situazione su P.R.I.S.M.: "
                f"Hai superato {esami_superati} esami su {totale_esami}, "
                f"conquistando {cfu_fatti} CFU su {totale_cfu} "
                f"(te ne mancano {cfu_mancanti}). "
                f"Hai {esami_in_attesa} esami in programma. "
            )

            if task_oggi_da_fare > 0:
                msg += f"Per oggi hai {task_oggi_da_fare} compiti di studio da completare."
            else:
                msg += "Per oggi non hai compiti di studio in scadenza."

            conn.close()
            if player:
                player.write_log(f"OCTAVIA [P.R.I.S.M.]: {msg}")
            return msg

        # -------------------------------------------------------------
        # 2. PROSSIMI ESAMI IN PROGRAMMA E COUNTDOWN GIORNI
        # -------------------------------------------------------------
        elif action == "get_exams":
            cur.execute("""
                SELECT id, nome, data FROM esami
                WHERE fatto = 0 AND nome NOT IN (SELECT nome FROM esami WHERE fatto = 1)
                ORDER BY data ASC, nome ASC
            """)
            rows = cur.fetchall()
            conn.close()

            if not rows:
                return "Non hai esami pianificati al momento nel tuo piano P.R.I.S.M."

            today = date.today()
            con_data = []
            senza_data = []

            for _id, nome, dt_str in rows:
                dt_str = dt_str.strip()
                if dt_str:
                    try:
                        d = datetime.strptime(dt_str, "%d-%m-%Y").date()
                        delta = (d - today).days
                        con_data.append((nome, dt_str, delta))
                    except ValueError:
                        senza_data.append(nome)
                else:
                    senza_data.append(nome)

            con_data.sort(key=lambda x: x[2])

            lines = []
            if con_data:
                lines.append("I tuoi prossimi appelli in calendario sono:")
                for sub, dt, gg in con_data:
                    if gg == 0:
                        lines.append(f"- {sub}: oggi!")
                    elif gg == 1:
                        lines.append(f"- {sub}: domani ({dt})")
                    elif gg > 1:
                        lines.append(f"- {sub}: il {dt} (tra {gg} giorni)")
                    else:
                        lines.append(f"- {sub}: sostenuto il {dt}")

            if senza_data:
                # Rimuove duplicati mantenendo l'ordine
                unici = list(dict.fromkeys(senza_data))
                lines.append(f"Esami da programmare senza data fissata: {', '.join(unici)}.")

            reply = " ".join(lines)
            if player:
                player.write_log(f"OCTAVIA [P.R.I.S.M.]: {reply}")
            return reply

        # -------------------------------------------------------------
        # 3. COMPITI DI STUDIO PER OGGI
        # -------------------------------------------------------------
        elif action == "get_today_tasks":
            today_str = date.today().strftime("%d-%m-%Y")
            cur.execute("""
                SELECT id, titolo, materia, completato FROM tasks
                WHERE scadenza = ?
                ORDER BY completato ASC, id ASC
            """, (today_str,))
            rows = cur.fetchall()

            if not rows:
                # Se oggi non ci sono compiti, cerca se ci sono compiti aperti imminenti
                cur.execute("""
                    SELECT id, titolo, materia, scadenza FROM tasks
                    WHERE completato = 0
                    ORDER BY id DESC LIMIT 3
                """)
                imminenti = cur.fetchall()
                conn.close()

                if imminenti:
                    esempi = [f"'{r[1]}'{' per ' + r[2] if r[2] else ''}" for r in imminenti]
                    return (
                        f"Non hai compiti di studio con scadenza oggi. "
                        f"Tuttavia hai compiti aperti in sospeso, come: {', '.join(esempi)}."
                    )
                return "Ottime notizie: per oggi non hai compiti di studio in scadenza e non hai task arretrati!"

            conn.close()
            lines = [f"Ecco i compiti di studio per oggi ({len(rows)}):"]
            for idx, (_id, tit, mat, comp) in enumerate(rows, 1):
                stato = "già completato" if comp else "da fare"
                mat_txt = f" [{mat}]" if mat else ""
                lines.append(f"{idx}. {tit}{mat_txt} ({stato})")

            reply = " ".join(lines)
            if player:
                player.write_log(f"OCTAVIA [P.R.I.S.M.]: {reply}")
            return reply

        # -------------------------------------------------------------
        # 4. TUTTI I COMPITI DI STUDIO APERTI
        # -------------------------------------------------------------
        elif action == "get_all_tasks":
            cur.execute("""
                SELECT id, titolo, materia, scadenza FROM tasks
                WHERE completato = 0
                ORDER BY id DESC LIMIT 8
            """)
            rows = cur.fetchall()
            cur.execute("SELECT COUNT(*) FROM tasks WHERE completato = 0")
            totale_aperti = cur.fetchone()[0]
            conn.close()

            if not rows:
                return "Complimenti! Non hai nessun compito di studio in sospeso su P.R.I.S.M."

            lines = [f"Hai {totale_aperti} compiti di studio da completare. Ecco i principali:"]
            for idx, (_id, tit, mat, scad) in enumerate(rows, 1):
                scad_txt = f" (scadenza: {scad})" if scad else ""
                mat_txt = f" per {mat}" if mat else ""
                lines.append(f"{idx}. '{tit}'{mat_txt}{scad_txt}")

            reply = " ".join(lines)
            if player:
                player.write_log(f"OCTAVIA [P.R.I.S.M.]: {reply}")
            return reply

        # -------------------------------------------------------------
        # 5. AGGIUNGERE UN NUOVO COMPITO DI STUDIO
        # -------------------------------------------------------------
        elif action == "add_task":
            if not title:
                conn.close()
                return "Per favore dimmi il titolo o l'argomento del compito da aggiungere."

            due_date = _parse_natural_date(raw_date)
            created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            cur.execute("""
                INSERT INTO tasks (titolo, materia, scadenza, completato, created_at, ricorrente_id)
                VALUES (?, ?, ?, 0, ?, 0)
            """, (title, subject, due_date, created_at))
            conn.commit()
            conn.close()

            mat_txt = f" per {subject}" if subject else ""
            reply = f"Registrato in P.R.I.S.M.! Ho aggiunto il compito '{title}'{mat_txt} con scadenza il {due_date}."
            if player:
                player.write_log(f"OCTAVIA [P.R.I.S.M.]: {reply}")
            return reply

        # -------------------------------------------------------------
        # 6. SEGNARE UN COMPITO COME COMPLETATO
        # -------------------------------------------------------------
        elif action == "complete_task":
            found_id = None
            found_title = ""

            if task_id is not None:
                cur.execute("SELECT id, titolo FROM tasks WHERE id = ? AND completato = 0", (task_id,))
                row = cur.fetchone()
                if row:
                    found_id, found_title = row[0], row[1]

            if found_id is None and title:
                cur.execute("""
                    SELECT id, titolo FROM tasks
                    WHERE completato = 0 AND (LOWER(titolo) LIKE LOWER(?) OR LOWER(?) LIKE LOWER(titolo))
                    ORDER BY id DESC LIMIT 1
                """, (f"%{title}%", title))
                row = cur.fetchone()
                if row:
                    found_id, found_title = row[0], row[1]

            if found_id is None and subject:
                cur.execute("""
                    SELECT id, titolo FROM tasks
                    WHERE completato = 0 AND LOWER(materia) LIKE LOWER(?)
                    ORDER BY id DESC LIMIT 1
                """, (f"%{subject}%",))
                row = cur.fetchone()
                if row:
                    found_id, found_title = row[0], row[1]

            if found_id is None:
                conn.close()
                return f"Non ho trovato un compito aperto che corrisponda a '{title or subject}'. Controlla i tuoi compiti aperti."

            completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                cur.execute("UPDATE tasks SET completato = 1, completed_at = ? WHERE id = ?", (completed_at, found_id))
            except sqlite3.OperationalError:
                cur.execute("UPDATE tasks SET completato = 1 WHERE id = ?", (found_id,))
            conn.commit()
            conn.close()

            reply = f"Bravissimo! Ho segnato come completato il compito '{found_title}' in P.R.I.S.M. Continua così!"
            if player:
                player.write_log(f"OCTAVIA [P.R.I.S.M.]: {reply}")
            return reply

        # -------------------------------------------------------------
        # 7. AGGIUNGERE O AGGIORNARE LA DATA DI UN ESAME
        # -------------------------------------------------------------
        elif action == "add_exam_date":
            if not subject:
                conn.close()
                return "Specificami la materia per cui vuoi fissare la data dell'esame."

            parsed_date = _parse_natural_date(raw_date)

            # Controlla se c'è un record vuoto per questa materia
            cur.execute("SELECT id FROM esami WHERE LOWER(nome) = LOWER(?) AND data = '' AND fatto = 0", (subject,))
            undated = cur.fetchone()

            if undated:
                cur.execute("UPDATE esami SET data = ? WHERE id = ?", (parsed_date, undated[0]))
            else:
                cur.execute("INSERT INTO esami (nome, data, fatto) VALUES (?, ?, 0)", (subject, parsed_date))

            # Inserisce automaticamente nella tabella previsioni per sincronia con P.R.I.S.M.
            cur.execute("INSERT OR IGNORE INTO esami_previsione (nome) VALUES (?)", (subject,))

            conn.commit()
            conn.close()

            reply = f"Perfetto, ho registrato la data dell'appello di {subject} per il {parsed_date} in P.R.I.S.M."
            if player:
                player.write_log(f"OCTAVIA [P.R.I.S.M.]: {reply}")
            return reply

        # -------------------------------------------------------------
        # 8. REGISTRARE UN ESAME COME SUPERATO
        # -------------------------------------------------------------
        elif action == "complete_exam":
            if not subject:
                conn.close()
                return "Dimmi quale esame hai superato!"

            cur.execute("UPDATE esami SET fatto = 1 WHERE LOWER(nome) = LOWER(?)", (subject,))
            cur.execute("DELETE FROM esami_previsione WHERE LOWER(nome) = LOWER(?)", (subject,))
            conn.commit()

            # Ricalcola i CFU aggiornati
            cur.execute("""
                SELECT COALESCE(SUM(cfu), 0) FROM piani_studi
                WHERE materia COLLATE NOCASE IN (SELECT nome FROM esami WHERE fatto = 1)
            """)
            nuovi_cfu = cur.fetchone()[0]

            cur.execute("SELECT COUNT(DISTINCT nome) FROM esami WHERE fatto = 1")
            tot_esami_fatti = cur.fetchone()[0]
            conn.close()

            reply = (
                f"Congratulazioni! Ho registrato l'esame di {subject} come superato in P.R.I.S.M.! "
                f"Ora hai raggiunto {nuovi_cfu} CFU con {tot_esami_fatti} esami completati. Un grande traguardo!"
            )
            if player:
                player.write_log(f"OCTAVIA [P.R.I.S.M.]: {reply}")
            return reply

        else:
            conn.close()
            return f"Azione '{action}' non riconosciuta per P.R.I.S.M."

    except Exception as exc:
        err_msg = f"Si è verificato un errore durante l'interazione con P.R.I.S.M.: {exc}"
        if player:
            try:
                player.write_log(f"OCTAVIA [P.R.I.S.M. Error]: {err_msg}")
            except Exception:
                pass
        return err_msg
