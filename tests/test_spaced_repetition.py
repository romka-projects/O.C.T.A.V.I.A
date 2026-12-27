"""
tests/test_spaced_repetition.py — Suite di test per l'algoritmo SM-2 (`core/spaced_repetition.py`),
l'estrazione documenti / pacchetti Prism Study (`actions/generate_study_package.py`)
e la modalità Interrogazione Vocale (`plugins/prism_study.py` + `core/tool_dispatcher.py`).
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

import pytest

from actions.generate_study_package import (
    ConceptNode,
    extract_text_from_document,
    flatten_mind_map_to_chart_nodes,
    generate_prism_study_package,
)
from core.spaced_repetition import (
    DEFAULT_EASE_FACTOR,
    MIN_EASE_FACTOR,
    SpacedRepetitionEngine,
    compute_sm2,
)
from core.tool_dispatcher import TOOL_DECLARATIONS
from plugins.prism_study import (
    evaluate_vocal_exam_answer,
    run_vocal_exam_command,
    start_vocal_exam,
)


def test_sm2_interval_progression_and_reset():
    day0 = date(2026, 12, 1)

    # 1ª ripetizione (quality=5): intervallo = 1 giorno, EF = 2.6
    reps, ef, interval, next_dt = compute_sm2(
        repetitions=0,
        ease_factor=DEFAULT_EASE_FACTOR,
        interval_days=0,
        quality=5,
        as_of=day0,
    )
    assert reps == 1
    assert interval == 1
    assert ef == pytest.approx(2.6, abs=1e-4)
    assert next_dt == day0 + timedelta(days=1)

    # 2ª ripetizione (quality=4): intervallo = 6 giorni, EF invariato a 2.6
    reps, ef, interval, next_dt = compute_sm2(
        repetitions=reps,
        ease_factor=ef,
        interval_days=interval,
        quality=4,
        as_of=next_dt,
    )
    assert reps == 2
    assert interval == 6
    assert ef == pytest.approx(2.6, abs=1e-4)
    assert next_dt == day0 + timedelta(days=7)

    # 3ª ripetizione (quality=5): EF = 2.7, intervallo = round(6 * 2.7) = 16
    reps, ef, interval, next_dt = compute_sm2(
        repetitions=reps,
        ease_factor=ef,
        interval_days=interval,
        quality=5,
        as_of=next_dt,
    )
    assert reps == 3
    assert ef == pytest.approx(2.7, abs=1e-4)
    assert interval == 16
    assert next_dt == day0 + timedelta(days=23)

    # Risposta errata (quality=2): reset repetitions=0 e interval=1
    reps, ef, interval, next_dt = compute_sm2(
        repetitions=reps,
        ease_factor=ef,
        interval_days=interval,
        quality=2,
        as_of=next_dt,
    )
    assert reps == 0
    assert interval == 1
    assert ef < 2.7

    # Floor minimo EF = 1.3 anche dopo molte risposte quality=0
    cur_ef = ef
    for _ in range(10):
        _, cur_ef, _, _ = compute_sm2(
            repetitions=0,
            ease_factor=cur_ef,
            interval_days=1,
            quality=0,
            as_of=day0,
        )
    assert cur_ef == MIN_EASE_FACTOR

    # Validazione input
    with pytest.raises(ValueError):
        compute_sm2(repetitions=0, ease_factor=2.5, interval_days=0, quality=6)
    with pytest.raises(ValueError):
        compute_sm2(repetitions=0, ease_factor=2.5, interval_days=0, quality=-1)


def test_srs_engine_sync_persistence_and_due_topics(tmp_path: Path):
    cache_dir = tmp_path / "study_cache"
    cache_dir.mkdir()
    state_file = tmp_path / "srs_state.json"

    pkg = {
        "title": "Ciclo di Krebs",
        "subject": "Biochimica",
        "flashcards": [
            {
                "front": "Dove avviene il Ciclo di Krebs?",
                "back": "Nella matrice mitocondriale delle cellule eucariotiche.",
            }
        ],
        "exam_questions": [
            {
                "question": "Quali coenzimi ridotti vengono prodotti nel Ciclo di Krebs?",
                "question_type": "open",
                "options": [],
                "answer": "NADH e FADH2 insieme a GTP/ATP e CO2.",
            }
        ],
    }
    (cache_dir / "krebs_package.json").write_text(json.dumps(pkg, ensure_ascii=False), encoding="utf-8")

    day0 = date(2026, 12, 4)
    engine = SpacedRepetitionEngine(state_path=state_file, study_cache_dir=cache_dir)
    added = engine.sync_from_study_cache(as_of=day0)
    assert added == 2
    assert state_file.exists()

    due_today = engine.get_due_topics(as_of=day0)
    assert len(due_today) == 2

    # Registra voto 5 sul primo argomento -> non è più in scadenza oggi, scade domani
    first_id = due_today[0].topic_id
    updated = engine.record_review(first_id, 5, as_of=day0)
    assert updated.interval_days == 1
    assert updated.next_review_date == (day0 + timedelta(days=1)).isoformat()

    # Ricarica da disco in nuova istanza per verificare persistenza reale
    engine2 = SpacedRepetitionEngine(state_path=state_file, study_cache_dir=cache_dir)
    assert len(engine2.get_due_topics(as_of=day0, sync_cache=False)) == 1
    assert len(engine2.get_due_topics(as_of=day0 + timedelta(days=1), sync_cache=False)) == 2


def test_document_extraction_and_prism_package_generation(tmp_path: Path):
    md_file = tmp_path / "appunti_genetica.md"
    md_file.write_text(
        "# Trascrizione del DNA\n"
        "La RNA polimerasi sintetizza mRNA in direzione 5' -> 3' leggendo il filamento stampo.\n",
        encoding="utf-8",
    )
    extracted = extract_text_from_document(md_file)
    assert "RNA polimerasi" in extracted

    # Mock deterministico della risposta JSON strutturata LLM
    fake_payload = {
        "title": "Trascrizione del DNA",
        "subject": "Genetica",
        "summary": "La trascrizione copia un segmento di DNA in mRNA tramite RNA polimerasi.",
        "key_concepts": ["RNA polimerasi", "Promotore", "Direzione 5'-3'"],
        "mind_map_root": {
            "id": "root_trasc",
            "label": "Trascrizione DNA",
            "relation": None,
            "children": [
                {"id": "n_enzima", "label": "RNA Polimerasi", "relation": "catalizzata da", "children": []},
                {"id": "n_prod", "label": "mRNA", "relation": "produce", "children": []},
            ],
        },
        "flashcards": [
            {"front": "Quale enzima catalizza la trascrizione?", "back": "La RNA polimerasi."}
        ],
        "exam_questions": [
            {
                "question": "In quale direzione viene sintetizzato l'mRNA?",
                "question_type": "closed",
                "options": ["5' -> 3'", "3' -> 5'", "Bidirezionale", "Casuale"],
                "answer": "5' -> 3'",
                "explanation": "I ribonucleotidi vengono aggiunti all'estremità 3'-OH.",
            }
        ],
        "chart_nodes": [],
    }

    cache_dir = tmp_path / "study_cache"
    srs = SpacedRepetitionEngine(state_path=tmp_path / "srs.json", study_cache_dir=cache_dir)

    package, saved_path = generate_prism_study_package(
        source_path=md_file,
        subject="Genetica",
        cache_dir=cache_dir,
        llm_call=lambda _prompt, _schema: json.dumps(fake_payload, ensure_ascii=False),
        srs_engine=srs,
    )

    assert saved_path.exists()
    assert package.subject == "Genetica"
    assert len(package.key_concepts) == 3
    assert len(package.exam_questions) == 1
    # chart_nodes auto-generati per _prism_chart_viewer.py
    assert len(package.chart_nodes) == 3
    assert package.chart_nodes[0].id == "root_trasc"
    assert package.chart_nodes[1].parent_id == "root_trasc"

    # Sincronizzato automaticamente con SM-2 (1 flashcard + 1 exam_question)
    assert len(srs.get_due_topics()) == 2


def test_vocal_exam_mode_and_tool_registration(tmp_path: Path):
    # Verifica registrazione del comando nel ToolDispatcher
    tool_names = {d["name"] for d in TOOL_DECLARATIONS}
    assert "vocal_exam" in tool_names

    srs = SpacedRepetitionEngine(
        state_path=tmp_path / "srs.json",
        study_cache_dir=tmp_path / "empty_cache",
    )
    srs.upsert_topic(
        "atp_sintasi",
        title="Fosforilazione Ossidativa",
        subject="Biochimica",
        question="Qual è la funzione dell'ATP sintasi?",
        answer="Utilizzare il gradiente protonico mitocondriale per sintetizzare ATP da ADP e fosfato.",
    )

    # 1. Avvio Interrogazione Vocale
    q_res = start_vocal_exam(subject="Biochimica", srs_engine=srs)
    assert q_res["status"] == "question_ready"
    assert q_res["topic_id"] == "atp_sintasi"
    assert "ATP sintasi" in q_res["spoken_prompt"]

    # 2. Risposta completa -> voto alto (4 o 5) e aggiornamento intervallo SM-2
    eval_res = evaluate_vocal_exam_answer(
        "Sfrutta il gradiente protonico mitocondriale per sintetizzare ATP partendo da ADP e fosfato.",
        srs_engine=srs,
    )
    assert eval_res["status"] == "evaluated"
    assert eval_res["quality"] >= 4
    assert eval_res["interval_days"] == 1
    assert eval_res["ease_factor"] >= 2.5

    # 3. Comando unificato `status` dopo il completamento -> 0 scaduti oggi
    status_txt = run_vocal_exam_command({"action": "status"}, srs_engine=srs)
    assert "Nessun argomento in scadenza oggi" in status_txt
