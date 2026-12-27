"""
Study Generator Action — Modulo integrato in Octavia per la generazione
automatica di pacchetti di studio Prism Study (concetti chiave, riassunti,
mappe concettuali, nodi per `_prism_chart_viewer.py`, flashcard e domande
d'esame aperte/chiuse) a partire da file `.pdf`, `.txt`, `.md` o testo libero.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, Field

from core.gemini import call_gemini_json
from core.logger import get_logger

logger = get_logger("core")
BASE_DIR = Path(__file__).resolve().parent.parent


# ── Schema Pydantic strutturato per Prism Study ─────────────────────────────


class ConceptNode(BaseModel):
    id: str = Field(description="ID univoco del nodo, es. 'node_1'")
    label: str = Field(description="Etichetta o concetto chiave del nodo")
    relation: Optional[str] = Field(
        default=None,
        description="Relazione con il nodo padre, es. 'composto da', 'causa'",
    )
    children: List["ConceptNode"] = Field(
        default_factory=list,
        description="Sotto-concetti collegati",
    )


ConceptNode.model_rebuild()


class FlashcardItem(BaseModel):
    front: str = Field(description="Domanda, termine chiave o concetto da indovinare")
    back: str = Field(description="Definizione precisa o risposta sintetica")


class ExamQuestionItem(BaseModel):
    question: str = Field(description="Testo della domanda d'esame universitario")
    question_type: str = Field(
        default="open",
        description="Tipo domanda: 'open' (risposta aperta orale/scritta) oppure 'closed' (scelta multipla)",
    )
    options: List[str] = Field(
        default_factory=list,
        description="Lista di 4 opzioni se question_type == 'closed', altrimenti lista vuota",
    )
    answer: str = Field(description="Risposta corretta completa o opzione corretta")
    explanation: str = Field(
        default="",
        description="Spiegazione didattica sintetica del perché la risposta è corretta",
    )


class ChartNodeItem(BaseModel):
    id: str = Field(description="ID univoco del nodo grafico")
    label: str = Field(description="Etichetta visualizzata nel viewer grafico")
    parent_id: Optional[str] = Field(default=None, description="ID del nodo padre (None per la radice)")
    relation: Optional[str] = Field(default=None, description="Relazione semantica con il nodo padre")
    level: int = Field(default=0, description="Profondità gerarchica (0 = radice)")


class StudyPackage(BaseModel):
    title: str = Field(description="Titolo chiaro e descrittivo dell'argomento")
    subject: str = Field(default="Universita", description="Materia universitaria di riferimento")
    summary: str = Field(description="Riassunto discorsivo, chiaro e strutturato in paragrafi essenziali")
    key_concepts: List[str] = Field(
        default_factory=list,
        description="Elenco puntato dei concetti chiave fondamentali per l'esame",
    )
    mind_map_root: ConceptNode = Field(description="Albero gerarchico della mappa concettuale")
    flashcards: List[FlashcardItem] = Field(
        default_factory=list,
        description="Lista di flashcard estratte dal testo",
    )
    exam_questions: List[ExamQuestionItem] = Field(
        default_factory=list,
        description="Domande d'esame universitario (sia 'open' che 'closed')",
    )
    chart_nodes: List[ChartNodeItem] = Field(
        default_factory=list,
        description="Lista piatta di nodi gerarchici per _prism_chart_viewer.py",
    )


def flatten_mind_map_to_chart_nodes(
    root: ConceptNode,
    *,
    parent_id: Optional[str] = None,
    level: int = 0,
) -> list[ChartNodeItem]:
    """Converte ricorsivamente l'albero `ConceptNode` in nodi piatti per `_prism_chart_viewer.py`."""
    nodes = [
        ChartNodeItem(
            id=root.id,
            label=root.label,
            parent_id=parent_id,
            relation=root.relation,
            level=level,
        )
    ]
    for child in root.children:
        nodes.extend(
            flatten_mind_map_to_chart_nodes(child, parent_id=root.id, level=level + 1)
        )
    return nodes


def extract_text_from_document(file_path: Path | str) -> str:
    """
    Estrae il testo da file `.pdf`, `.txt`, `.md` (e altri formati supportati dal file_processor).
    Per i PDF usa in ordine: `pypdf`, `pymupdf` (`fitz`), `actions.file_processor`, `pdfplumber`, `PyPDF2`.
    """
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"File sorgente non trovato: {path}")

    suffix = path.suffix.lower()

    if suffix in (".txt", ".md", ".markdown"):
        return path.read_text(encoding="utf-8", errors="ignore").strip()

    if suffix == ".pdf":
        # 1. pypdf
        try:
            import pypdf  # type: ignore

            reader = pypdf.PdfReader(str(path))
            pages = [page.extract_text() or "" for page in reader.pages]
            text = "\n\n".join(p.strip() for p in pages if p.strip())
            if text:
                return text
        except ImportError:
            pass
        except Exception as e:
            logger.warning("pypdf extraction failed for %s: %s", path.name, e)

        # 2. pymupdf (fitz)
        try:
            import fitz  # type: ignore

            with fitz.open(str(path)) as doc:
                pages = [page.get_text("text") or "" for page in doc]
            text = "\n\n".join(p.strip() for p in pages if p.strip())
            if text:
                return text
        except ImportError:
            pass
        except Exception as e:
            logger.warning("pymupdf extraction failed for %s: %s", path.name, e)

        # 3. Fallback file_processor nativo (pdfplumber / PyPDF2)
        try:
            from actions.file_processor import extract_text_from_file

            text = (extract_text_from_file(str(path)) or "").strip()
            if text:
                return text
        except Exception as e:
            logger.warning("file_processor fallback failed for %s: %s", path.name, e)

        raise RuntimeError(
            f"Impossibile estrarre testo dal PDF '{path.name}'. "
            "Installa 'pypdf' o 'pymupdf' (pip install pypdf pymupdf)."
        )

    # Altri formati (es. .docx, .pptx) -> delega al file_processor nativo
    try:
        from actions.file_processor import extract_text_from_file

        return (extract_text_from_file(str(path)) or "").strip()
    except Exception:
        return path.read_text(encoding="utf-8", errors="ignore").strip()


def generate_prism_study_package(
    *,
    source_path: Optional[str | Path] = None,
    topic_description: Optional[str] = None,
    subject: str = "Universita",
    ui=None,
    cache_dir: Optional[Path] = None,
    llm_call=None,
    srs_engine=None,
) -> tuple[StudyPackage, Path]:
    """
    Estrae il testo da file (`.pdf`, `.txt`, `.md`) o descrizione, genera il pacchetto
    JSON completo per Prism Study, popola i `chart_nodes`, salva in `memory/study_cache/`
    e sincronizza le domande/flashcard con l'engine SM-2.
    """
    raw_text = ""
    if source_path and Path(source_path).exists():
        raw_text = extract_text_from_document(source_path)
    elif ui and hasattr(ui, "current_file") and ui.current_file:
        curr = ui.current_file
        if Path(curr).exists():
            raw_text = extract_text_from_document(curr)

    if not raw_text and topic_description:
        raw_text = topic_description.strip()

    if not raw_text:
        raise ValueError("Nessun testo o file valido (.pdf, .txt, .md) fornito per la generazione del pacchetto.")

    prompt = (
        "Sei il modulo di analisi didattica universitaria avanzata di Octavia (P.R.I.S.M. Study). "
        "Analizza il seguente materiale e strutturalo in un pacchetto di studio universitario completo.\n\n"
        "Regole didattiche:\n"
        "1. Lingua: tutto l'output deve essere rigorosamente in lingua italiana.\n"
        "2. Concetti chiave (`key_concepts`): estrai 5-10 concetti fondamentali per l'esame.\n"
        "3. Mappa Concettuale (`mind_map_root`): gerarchia ad albero chiara con relazioni logiche.\n"
        "4. Flashcard (`flashcards`): domande incisive per active recall.\n"
        "5. Domande d'esame (`exam_questions`): includi sia domande aperte ('open', stile orale universitario) "
        "sia domande chiuse ('closed', con 4 opzioni e spiegazione).\n"
        f"6. Materia di riferimento: {subject or 'Universita'}.\n\n"
        f"Testo da elaborare:\n{raw_text[:15000]}\n"
    )

    caller = llm_call or call_gemini_json
    json_schema_dict = StudyPackage.model_json_schema()
    response_json = caller(prompt, json_schema_dict)
    package = StudyPackage.model_validate_json(response_json)

    if not package.subject or package.subject == "Universita":
        package.subject = subject or "Universita"

    # Garantisce sempre la presenza dei nodi piatti per `_prism_chart_viewer.py`
    if not package.chart_nodes and package.mind_map_root:
        package.chart_nodes = flatten_mind_map_to_chart_nodes(package.mind_map_root)

    # Salvataggio cache locale in memory/study_cache/
    out_dir = Path(cache_dir) if cache_dir is not None else (BASE_DIR / "memory" / "study_cache")
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_title = "".join(c if c.isalnum() else "_" for c in package.title)[:36].strip("_") or "study"
    cache_file = out_dir / f"{safe_title}_package.json"
    cache_file.write_text(package.model_dump_json(indent=4), encoding="utf-8")

    # Sincronizzazione automatica con l'engine SM-2
    try:
        if srs_engine is not None:
            srs_engine.sync_from_study_cache()
        else:
            from core.spaced_repetition import sync_study_cache_to_srs

            sync_study_cache_to_srs()
    except Exception as e:
        logger.warning("Sincronizzazione SRS post-generazione fallita: %s", e)

    return package, cache_file


def _format_package_markdown(package: StudyPackage) -> str:
    output_markdown = f"# 📚 {package.title}\n\n## 📝 Riassunto\n{package.summary}\n\n"

    if package.key_concepts:
        output_markdown += "## 🔑 Concetti Chiave\n"
        for kc in package.key_concepts:
            output_markdown += f"- {kc}\n"
        output_markdown += "\n"

    output_markdown += "## 🧠 Mappa Concettuale (Struttura)\n"

    def _format_node(node: ConceptNode, depth: int = 0) -> str:
        indent = "  " * depth
        rel_str = f" *({node.relation})*" if node.relation else ""
        res = f"{indent}- **{node.label}**{rel_str}\n"
        for child in node.children:
            res += _format_node(child, depth + 1)
        return res

    output_markdown += _format_node(package.mind_map_root)

    if package.flashcards:
        output_markdown += f"\n## 🗂️ Flashcard ({len(package.flashcards)} carte)\n"
        for idx, fc in enumerate(package.flashcards, 1):
            output_markdown += f"**{idx}. D:** {fc.front}\n   *R:* {fc.back}\n\n"

    if package.exam_questions:
        output_markdown += f"\n## 🎓 Domande d'Esame ({len(package.exam_questions)})\n"
        for idx, eq in enumerate(package.exam_questions, 1):
            kind = "Aperta" if eq.question_type == "open" else "Chiusa"
            output_markdown += f"**{idx}. [{kind}]** {eq.question}\n"
            for opt in eq.options:
                output_markdown += f"   - {opt}\n"
            output_markdown += f"   *Soluzione:* {eq.answer}\n\n"

    return output_markdown


def handler(parameters: dict = None, player=None, ui=None, **kwargs) -> str:
    """Gestore dell'azione richiamato dal dispatcher di Octavia."""
    ui = player or ui
    params = parameters if parameters is not None else kwargs.get("params", {})
    if not isinstance(params, dict):
        params = {}

    source_path = params.get("source_path")
    topic_desc = params.get("topic_description")
    subject = str(params.get("subject") or "Universita").strip()

    try:
        package, cache_file = generate_prism_study_package(
            source_path=source_path,
            topic_description=topic_desc,
            subject=subject,
            ui=ui,
        )
        output_markdown = _format_package_markdown(package)
        if ui and hasattr(ui, "show_content"):
            ui.show_content(f"Studio: {package.title}", output_markdown)

        return (
            f"Pacchetto di studio Prism '{package.title}' generato e salvato in {cache_file.name}! "
            f"Include {len(package.key_concepts)} concetti chiave, {len(package.flashcards)} flashcard, "
            f"{len(package.exam_questions)} domande d'esame e {len(package.chart_nodes)} nodi grafici "
            "già sincronizzati con lo schedulatore SM-2."
        )
    except Exception as e:
        logger.error("Errore durante la generazione del pacchetto di studio: %s", e, exc_info=True)
        return f"Errore durante la generazione del pacchetto di studio: {e}"


# Dichiarazione TOOL per l'auto-scoperta da parte del sistema di azioni di Octavia
TOOL = {
    "name": "generate_study_package",
    "description": (
        "Genera un pacchetto di studio universitario completo per Prism Study (concetti chiave, "
        "riassunto strutturato, mappa concettuale con nodi grafici per _prism_chart_viewer.py, "
        "flashcard e domande d'esame aperte/chiuse) partendo da un file locale (.pdf, .txt, .md) "
        "o da un argomento fornito dall'utente, sincronizzandolo con l'engine SM-2."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "source_path": {
                "type": "STRING",
                "description": "Percorso opzionale del file locale (.pdf, .txt, .md, .docx) da analizzare. Se vuoto, usa il file attivo.",
            },
            "topic_description": {
                "type": "STRING",
                "description": "Argomento o testo specifico da cui generare il materiale di studio, se non viene fornito un file.",
            },
            "subject": {
                "type": "STRING",
                "description": "Materia universitaria di riferimento (es. 'Biologia', 'Biochimica', 'Genetica').",
            },
        },
        "required": [],
    },
    "handler": handler,
}
