from memory.config_manager import save_json_atomic
import copy
import json
import re
from datetime import datetime
from threading import RLock
from pathlib import Path
import sys


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent

    return Path(__file__).resolve().parent.parent

BASE_DIR         = get_base_dir()
MEMORY_PATH      = BASE_DIR / "memory" / "long_term.json"
_lock            = RLock()
MAX_VALUE_LENGTH = 380


# ── Perché qui sono presenti due limiti numerici distinti ────────────────────
#
# In precedenza esisteva un solo limite: MEMORY_MAX_CHARS = 2200, applicato all'intero store.
# Era un limite di *archiviazione*, necessario perché l'intera memoria veniva incollata nel prompt
# di sistema a ogni connessione. Raggiunto il limite, venivano eliminate le voci più vecchie.
#
# Archiviazione su disco e budget del prompt sono ora due aspetti separati:
#
#   MEMORY_MAX_CHARS  — protezione contro loop anomali di scrittura.
#   PROMPT_CORE_CHARS — contenuto effettivo iniettato nel prompt di sistema a ogni sessione.
#                       Le sessioni si connettono più rapidamente con meno token.
#
# Tutto ciò che eccede il blocco core rimane su disco e viene recuperato su richiesta dallo strumento
# recall_memory — vedi search_memory() e format_memory_for_prompt().
MEMORY_MAX_CHARS  = 200_000
PROMPT_CORE_CHARS = 1200
PROMPT_INDEX_CHARS = 4000
# Numero massimo di voci che una singola categoria può apportare al blocco core, in modo che chi ha molte preferenze includa comunque le altre relazioni nel prompt.

PROMPT_MAX_PER_CATEGORY = 8


def _empty_memory() -> dict:
    return {
        "identity":        {},
        "workspace_state": {},
        "preferences":     {},
        "projects":        {},
        "relationships":   {},
        "wishes":          {},
        "notes":           {},

    }

_cached_memory_data: dict | None = None
_cached_memory_mtime: float = 0.0
_is_dirty: bool = False


def load_memory() -> dict:
    global _cached_memory_data, _cached_memory_mtime, _is_dirty
    with _lock:
        if _cached_memory_data is not None and not _is_dirty:
            try:
                if MEMORY_PATH.exists() and MEMORY_PATH.stat().st_mtime == _cached_memory_mtime:
                    return copy.deepcopy(_cached_memory_data)
            except Exception:
                pass

        data = None
        for path in (MEMORY_PATH, MEMORY_PATH.with_suffix(".bak")):
            if path.exists():
                try:
                    loaded = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        data = loaded
                        break
                except Exception as e:
                    print(f"[Memory] ⚠️ Load error on {path.name}: {e}")

        if data is None:
            data = _empty_memory()

        base = _empty_memory()
        for key in base:
            if key not in data:
                data[key] = {}

        try:
            if MEMORY_PATH.exists():
                _cached_memory_mtime = MEMORY_PATH.stat().st_mtime
        except Exception:
            _cached_memory_mtime = 0.0

        _cached_memory_data = copy.deepcopy(data)
        _is_dirty = False
        return copy.deepcopy(data)


def _all_entries(memory: dict) -> list[tuple]:
    entries = []
    for cat, items in memory.items():
        if cat in ("identity", "workspace_state") or not isinstance(items, dict):
            continue

        for key, entry in items.items():
            if cat == "projects" and key == "active_workspace_state":
                continue

            if isinstance(entry, dict) and "value" in entry:
                entries.append((cat, key, entry))

    return entries

# Impostato da main.py in modo che il troncamento raggiunga il log delle attività; eliminare un dato fornito dall'utente segnalandolo solo su stdout comprometterebbe l'affidabilità.

_trim_notifier = None


def set_trim_notifier(fn) -> None:
    """Registra un callable(str) per segnalare all'utente la riduzione della memoria."""
    global _trim_notifier
    _trim_notifier = fn


def _trim_to_limit(memory: dict) -> dict:
    if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
        return memory

    entries = _all_entries(memory)
    entries.sort(key=lambda t: t[2].get("updated", "0000-00-00"))
    dropped = []
    for cat, key, _ in entries:
        if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
            break

        del memory[cat][key]
        dropped.append(f"{cat}/{key}")
        print(f"[Memory] 🗑️  Trimmed {cat}/{key}")

    if dropped and _trim_notifier:
        try:
            _trim_notifier(
                f"SYS: Memory full — forgot {len(dropped)} oldest entries "
                f"({', '.join(dropped[:3])}{'…' if len(dropped) > 3 else ''})"

            )

        except Exception:
            pass

    return memory


def save_memory(memory: dict) -> None:
    if not isinstance(memory, dict):
        return

    memory = _trim_to_limit(memory)
    try:
        MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)

    except Exception as e:
        print(f"[Memory] ⚠️ Failed to create memory dir: {e}")

    global _cached_memory_data, _cached_memory_mtime, _is_dirty
    with _lock:
        save_json_atomic(MEMORY_PATH, memory, indent=2, backup=True)
        _cached_memory_data = copy.deepcopy(memory)
        try:
            _cached_memory_mtime = MEMORY_PATH.stat().st_mtime
        except Exception:
            _cached_memory_mtime = 0.0
        _is_dirty = False
    try:
        from memory.semantic_index import get_semantic_index
        get_semantic_index().mark_dirty()
    except Exception:
        pass


def _truncate_value(val: str) -> str:
    if isinstance(val, str) and len(val) > MAX_VALUE_LENGTH:
        return val[:MAX_VALUE_LENGTH].rstrip() + "…"

    return val


def _recursive_update(target: dict, updates: dict) -> bool:
    changed = False
    for key, value in updates.items():
        if value is None:
            continue

        if isinstance(value, str) and not value.strip():
            continue

        if isinstance(value, dict) and "value" not in value:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
                changed = True

            if _recursive_update(target[key], value):
                changed = True

        else:
            new_val  = _truncate_value(str(value["value"] if isinstance(value, dict) else value))
            entry    = {"value": new_val, "updated": datetime.now().strftime("%Y-%m-%d")}
            existing = target.get(key, {})
            if not isinstance(existing, dict) or existing.get("value") != new_val:
                target[key] = entry
                changed = True

    return changed


def update_memory(memory_update: dict) -> dict:
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()
    with _lock:
        memory = load_memory()
        if _recursive_update(memory, memory_update):
            save_memory(memory)
            print(f"[Memory] 💾 Saved: {list(memory_update.keys())}")
        return memory


def _entry_value(entry) -> str:
    """Accetta sia il formato {'value': ..., 'updated': ...} che una stringa semplice,

    per retrocompatibilità con le versioni precedenti."""
    if isinstance(entry, dict):
        return str(entry.get("value", "") or "").strip()

    return str(entry or "").strip()


def _pretty(key: str) -> str:
    return key.replace("_", " ").strip()

# L'identità è sempre nel prompt; le altre categorie competono per il budget rimanente per recenza.
_CATEGORY_LABELS = {
    "preferences":   "Preferences",
    "projects":      "Active projects / goals",
    "relationships": "People in their life",
    "wishes":        "Wishes / plans",
    "notes":         "Notes",

}

_IDENTITY_FIELDS = ["name", "age", "birthday", "city", "job",
                    "language", "school", "nationality"]


def format_identity_for_prompt(memory: dict | None) -> str:
    """
    Restituisce SOLO il blocco essenziale d'identità dell'utente (più lo stato
    dell'area di lavoro attiva se presente), senza caricare intere categorie o file
    del vault nel prompt di sistema ad ogni turno.
    """
    if not memory:
        return ""

    core_lines: list[str] = []
    identity = memory.get("identity", {}) or {}
    for field in _IDENTITY_FIELDS:
        val = _entry_value(identity.get(field))
        if not val:
            continue
        if field == "language":
            core_lines.append(
                f"Has spoken to you in: {val} (an observation about the past — "
                "always answer in the language of their CURRENT message)"
            )
        else:
            core_lines.append(f"{field.title()}: {val}")

    for key, entry in identity.items():
        if key in _IDENTITY_FIELDS:
            continue
        val = _entry_value(entry)
        if val:
            core_lines.append(f"{_pretty(key).title()}: {val}")

    try:
        ws = memory.get("workspace_state", {}) or {}
        ws_lines: list[str] = []
        proj_val = _entry_value(ws.get("active_project"))
        task_val = _entry_value(ws.get("last_task"))
        next_val = _entry_value(ws.get("next_step"))
        sum_val = _entry_value(ws.get("summary"))
        if proj_val:
            ws_lines.append(f"  - Progetto attivo: {proj_val[:140]}")
        if task_val:
            ws_lines.append(f"  - Ultimo task/file toccato: {task_val[:160]}")
        if next_val:
            ws_lines.append(f"  - Prossimo step rimasto: {next_val[:160]}")
        if sum_val and not (proj_val and task_val):
            ws_lines.append(f"  - Stato ultima sessione: {sum_val[:220]}")
        if ws_lines:
            core_lines.append("")
            core_lines.append(
                "[ACTIVE WORKSPACE STATE — NON recitare all'avvio; tienilo pronto in silenzio "
                "e riprendi da qui appena l'utente dice 'riprendiamo'/'continuiamo' o nomina il progetto]:"
            )
            core_lines.extend(ws_lines)
    except Exception:
        pass

    if not core_lines:
        return ""

    out = [
        "[IDENTITÀ ESSENZIALE UTENTE — usa in modo naturale, mai come elenco; "
        "per altri dettagli o note del vault usa 'recall_memory' o il contesto RAG pertinente]",
        *core_lines,
    ]
    return "\n".join(out) + "\n"


def retrieve_relevant_context(
    query: str,
    top_k: int = 5,
    *,
    index=None,
    max_chars: int = 1800,
) -> str:
    """
    Recupera tramite `SemanticIndex` (RAG locale ibrido) esclusivamente i `top_k`
    frammenti più pertinenti alla query da `memory/vault/` e `memory/long_term.json`.
    """
    clean_query = (query or "").strip()
    if not clean_query:
        return ""
    try:
        from memory.semantic_index import get_semantic_index
        idx = index if index is not None else get_semantic_index()
        return idx.retrieve_relevant_context(clean_query, top_k=top_k, max_chars=max_chars)
    except Exception as e:
        print(f"[Memory] ⚠️ Semantic retrieval error: {e}")
        return ""


def format_memory_for_prompt(memory: dict | None) -> str:
    """Costruisce il blocco di memoria da inserire nel prompt di sistema.

    Include tre componenti:
      1. IDENTITÀ — sempre, per intero (nome, lingua, ecc.).
      2. RECENTI  — le voci aggiornate più di recente da ciascuna categoria, fino a PROMPT_CORE_CHARS.
      3. INDICE   — elenco delle chiavi archiviate su disco, con valori omessi per risparmiare token.

    L'indice consente a recall_memory di individuare istantaneamente le informazioni salvate."""
    if not memory:
        return ""

    core_lines: list[str] = []

    # 1. Identità — sempre, per intero
    identity = memory.get("identity", {}) or {}
    for field in _IDENTITY_FIELDS:
        val = _entry_value(identity.get(field))
        if not val:
            continue

        if field == "language":
            # Etichettata come osservazione, non come impostazione fissa. Un'indicazione rigida scritta mesi fa sembrerebbe un ordine permanente.

            core_lines.append(
                f"Has spoken to you in: {val} (an observation about the past — "
                f"always answer in the language of their CURRENT message)")

        else:
            core_lines.append(f"{field.title()}: {val}")

    for key, entry in identity.items():
        if key in _IDENTITY_FIELDS:
            continue

        val = _entry_value(entry)
        if val:
            core_lines.append(f"{_pretty(key).title()}: {val}")

    # 1b. Stato area di lavoro attiva — sempre incluso nel budget core (priorità continuità operativa)
    try:
        ws = memory.get("workspace_state", {}) or {}
        ws_lines: list[str] = []
        proj_val = _entry_value(ws.get("active_project"))
        task_val = _entry_value(ws.get("last_task"))
        next_val = _entry_value(ws.get("next_step"))
        sum_val  = _entry_value(ws.get("summary"))
        if not (proj_val or task_val or next_val or sum_val):
            proj_ws = (memory.get("projects", {}) or {}).get("active_workspace_state")
            sum_val = _entry_value(proj_ws)

        if not (proj_val or task_val or next_val or sum_val):
            sessions = memory.get("sessions", [])
            if isinstance(sessions, list) and sessions:
                last_sess = sessions[-1]
                if isinstance(last_sess, dict):
                    sum_val = str(last_sess.get("summary", "") or "").strip()

        if proj_val:
            ws_lines.append(f"  - Progetto attivo: {proj_val[:140]}")

        if task_val:
            ws_lines.append(f"  - Ultimo task/file toccato: {task_val[:160]}")

        if next_val:
            ws_lines.append(f"  - Prossimo step rimasto: {next_val[:160]}")

        if sum_val and not (proj_val and task_val):
            ws_lines.append(f"  - Stato ultima sessione: {sum_val[:220]}")

        if ws_lines:
            core_lines.append("")
            core_lines.append(
                "[ACTIVE WORKSPACE STATE — NON recitare all'avvio; tienilo pronto in silenzio "
                "e riprendi da qui appena l'utente dice 'riprendiamo'/'continuiamo' o nomina il progetto]:"

            )
            core_lines.extend(ws_lines)

    except Exception as _ws_err:
        print(f"[Memory] ⚠️ Workspace state format error: {_ws_err}")

    # 2. Tutto il resto, ordinato per aggiornamento più recente
    rest: list[tuple[str, str, str, str]] = []   # (updated, cat, key, value)
    for cat in _CATEGORY_LABELS:
        for key, entry in (memory.get(cat, {}) or {}).items():
            if cat == "projects" and key == "active_workspace_state":
                continue

            val = _entry_value(entry)
            if not val:
                continue

            updated = (entry.get("updated", "") if isinstance(entry, dict) else "") or "0000-00-00"
            rest.append((updated, cat, key, val))

    rest.sort(key=lambda t: t[0], reverse=True)

    used    = sum(len(l) + 1 for l in core_lines)
    core_budget = max(PROMPT_CORE_CHARS, used + 450)
    shown: dict[str, list[str]] = {}
    overflow: dict[str, list[str]] = {}

    # La recenza determina l'ordine, ma nessuna singola categoria può occupare l'intero budget. Senza questo tetto, le categorie che cambiano meno spesso ma contano di più verrebbero sommerse.

    per_cat_used: dict[str, int] = {}
    for _updated, cat, key, val in rest:
        line = f"  - {_pretty(key).title()}: {val}"
        if (per_cat_used.get(cat, 0) < PROMPT_MAX_PER_CATEGORY
                and used + len(line) + 1 <= core_budget):

            shown.setdefault(cat, []).append(line)
            per_cat_used[cat] = per_cat_used.get(cat, 0) + 1
            used += len(line) + 1

        else:
            overflow.setdefault(cat, []).append(_pretty(key))

    # The index is a table of contents, so it is interleaved across categories
    # rather than continuing in recency order. Sorted by recency it would list
    # twenty-four preferences before the first relationship, and the one entry
    # the index exists for — the old fact the model has no other way to know
    # about — would fall off the end.
    indexed: list[str] = []
    if overflow:
        cats  = [c for c in _CATEGORY_LABELS if overflow.get(c)]
        cursor = {c: 0 for c in cats}
        while cats:
            for cat in list(cats):
                i = cursor[cat]
                if i >= len(overflow[cat]):
                    cats.remove(cat)
                    continue

                indexed.append(overflow[cat][i])
                cursor[cat] = i + 1

    for cat, label in _CATEGORY_LABELS.items():
        if shown.get(cat):
            core_lines.append("")
            core_lines.append(f"{label}:")
            core_lines.extend(shown[cat])

    if not core_lines and not indexed:
        return ""

    out = [
        "[WHAT YOU KNOW ABOUT THIS PERSON — use naturally, never recite like a list]",
        *core_lines,

    ]

    # 3. Indice di quanto archiviato su disco ma non incluso in questo prompt (entro budget PROMPT_INDEX_CHARS)
    if overflow:
        out.append("")
        out.append(
            "[INDICE CHIAVI IN MEMORIA A LUNGO TERMINE — dati memorizzati su disco non mostrati per intero qui.\n"
            " Quando l'utente chiede informazioni su questi temi, amici, preferenze o progetti, chiama TASSATIVAMENTE\n"
            " lo strumento 'recall_memory' con la parola chiave corrispondente PRIMA di rispondere o dire che non ricordi]:"
        )
        index_used = 0
        omitted = 0
        for cat, label in _CATEGORY_LABELS.items():
            cat_keys = overflow.get(cat, [])
            if not cat_keys:
                continue
            prefix = f"  - {label} ({cat}): "
            accepted: list[str] = []
            line_len = len(prefix)
            for idx_k, k_name in enumerate(cat_keys):
                add_len = len(k_name) + (2 if accepted else 0)
                if index_used + line_len + add_len + 1 > PROMPT_INDEX_CHARS:
                    omitted += len(cat_keys) - idx_k
                    break
                accepted.append(k_name)
                line_len += add_len
            if accepted:
                line = prefix + ", ".join(accepted)
                out.append(line)
                index_used += len(line) + 1
        if omitted > 0:
            out.append(f"  - (... e altre {omitted} chiavi archiviate: usa 'recall_memory' per cercarle)")

    return "\n".join(out) + "\n"


# ── Recall ────────────────────────────────────────────────────────────────────

_SYNONYMS: dict[str, list[str]] = {
    "amico": ["friend", "best_friend", "relationships"],
    "amici": ["friend", "best_friend", "relationships"],
    "amica": ["friend", "relationships", "amica"],
    "sorella": ["sister", "relationships"],
    "sorelle": ["sister", "relationships"],
    "mamma": ["mother", "madre", "relationships"],
    "madre": ["mother", "relationships"],
    "padre": ["father", "papa", "relationships"],
    "papa": ["father", "relationships"],
    "musica": ["music", "song", "band", "favorite_song", "favorite_band"],
    "canzone": ["song", "music", "band", "favorite_song"],
    "canzoni": ["song", "music", "band", "favorite_song"],
    "gruppo": ["band", "music", "favorite_band"],
    "band": ["band", "music", "song", "favorite_band"],
    "lavoro": ["job", "work", "mother_job"],
    "ragazza": ["girlfriend", "daniele", "relationships"],
    "fidanzata": ["girlfriend", "relationships"],
    "progetto": ["project", "projects", "app"],
    "progetti": ["project", "projects", "app"],
    "studio": ["study", "notes", "projects"],
    "universita": ["university", "notes", "projects", "cfu"],
    "esame": ["university", "notes", "projects", "cfu"],
    "esami": ["university", "notes", "projects", "cfu"],
    "compleanno": ["birthday", "identity"],
    "citta": ["city", "identity"],
    "eta": ["age", "identity"],
    "lingua": ["language", "identity"],
    "cibo": ["food", "preferences", "favorite_food"],
    "mangiare": ["food", "preferences", "favorite_food"],

}


def _score(query_words: set[str], cat: str, key: str, value: str) -> int:
    """Rilevanza lessicale con espansione di sinonimi per ricerca istantanea bilingue."""
    hay_key = _pretty(key).lower()
    raw_key = key.lower()
    hay_val = value.lower()
    score   = 0
    for w in query_words:
        if not w:
            continue

        if w == hay_key or w == raw_key:
            score += 15

        elif w in hay_key or w in raw_key:
            score += 8

        if w in hay_val:
            score += 4

        if w in cat:
            score += 2

    return score


def search_memory(query: str, limit: int = 25) -> str:
    """Find stored facts matching `query`. Backs the recall_memory tool.



    If query is empty, returns an organized catalog of all stored facts.

    Includes synonym expansion (Italian <-> English) to avoid missing stored context."""
    memory = load_memory()
    raw_words = [w for w in re.split(r"[^\w]+", (query or "").lower()) if len(w) > 1]

    expanded_words: set[str] = set(raw_words)
    for rw in raw_words:
        if rw in _SYNONYMS:
            expanded_words.update(_SYNONYMS[rw])

    rows: list[tuple[int, str, str, str]] = []
    for cat, items in memory.items():
        if not isinstance(items, dict):
            continue                     # skip 'sessions', which is a list

        for key, entry in items.items():
            val = _entry_value(entry)
            if not val:
                continue

            s = _score(expanded_words, cat, key, val) if expanded_words else 1
            if s > 0:
                rows.append((s, cat, key, val))

    if not rows:
        if query:
            rag_fallback = retrieve_relevant_context(query, top_k=min(max(1, limit), 5))
            if rag_fallback:
                return rag_fallback.strip()
        return (f"Nessun dato trovato in memoria per '{query}'." if query
                else "Nessuna informazione archiviata in memoria a lungo termine.")

    rows.sort(key=lambda r: (-r[0], r[1], r[2]))
    lines = [f"[{cat}] {_pretty(key)}: {val}" for _s, cat, key, val in rows[:max(1, limit)]]
    head  = (f"Dati in memoria per '{query}':" if query
             else "Tutti i dati archiviati in memoria a lungo termine:")

    more  = (f"\n(+{len(rows) - len(lines)} altri elementi — affina la ricerca con un termine specifico)"
             if len(rows) > len(lines) else "")

    return head + "\n" + "\n".join(lines) + more


def all_entries_for_ui() -> list[dict]:
    """Elenco per il pannello memoria: ciò che Octavia conosce e data di apprendimento.

    Ordinato dal più recente per visualizzare subito gli ultimi aggiornamenti."""
    memory = load_memory()
    rows = []
    for cat, items in memory.items():
        if not isinstance(items, dict):
            continue

        for key, entry in items.items():
            val = _entry_value(entry)
            if not val:
                continue

            rows.append({
                "category": cat,
                "key":      key,
                "value":    val,
                "updated":  (entry.get("updated", "") if isinstance(entry, dict) else ""),

            })

    rows.sort(key=lambda r: (r["updated"] or "0000-00-00"), reverse=True)
    return rows


def remember(key: str, value: str, category: str = "notes") -> str:
    valid = {"identity", "workspace_state", "preferences", "projects", "relationships", "wishes", "notes"}
    if category not in valid:
        category = "notes"

    update_memory({category: {key: {"value": value}}})
    return f"Remembered: {category}/{key} = {value}"


def update_workspace_state(
    active_project: str = "",
    last_task: str = "",
    next_step: str = "",
    summary: str = "",

) -> dict:
    """Aggiorna lo stato prioritario dell'area di lavoro attiva (Active Workspace State)."""
    try:
        updates: dict[str, dict] = {}
        if active_project and active_project.strip():
            updates["active_project"] = {"value": active_project.strip()[:160]}

        if last_task and last_task.strip():
            updates["last_task"] = {"value": last_task.strip()[:180]}

        if next_step and next_step.strip():
            updates["next_step"] = {"value": next_step.strip()[:180]}

        if summary and summary.strip():
            updates["summary"] = {"value": summary.strip()[:260]}

        if not updates:
            return load_memory()

        compact = " | ".join(
            p for p in (
                f"Progetto: {active_project.strip()}" if active_project.strip() else "",
                f"Ultimo task: {last_task.strip()}" if last_task.strip() else "",
                f"Prossimo step: {next_step.strip()}" if next_step.strip() else "",
                summary.strip() if (summary.strip() and not (active_project or last_task)) else "",

            )
            if p

        )
        payload: dict = {"workspace_state": updates}
        if compact:
            payload["projects"] = {"active_workspace_state": {"value": compact[:280]}}

        return update_memory(payload)

    except Exception as e:
        print(f"[Memory] ⚠️ update_workspace_state error: {e}")
        return {}


def get_workspace_state(memory: dict | None = None) -> dict:
    """Restituisce il dizionario dello stato dell'area di lavoro attiva."""
    try:
        mem = memory if isinstance(memory, dict) else load_memory()
        ws = mem.get("workspace_state", {}) or {}
        return {
            "active_project": _entry_value(ws.get("active_project")),
            "last_task":      _entry_value(ws.get("last_task")),
            "next_step":      _entry_value(ws.get("next_step")),
            "summary":        _entry_value(ws.get("summary")),

        }

    except Exception:
        return {}


def forget(key: str, category: str = "notes") -> str:
    memory = load_memory()
    cat    = memory.get(category, {})
    if key in cat:
        del cat[key]
        memory[category] = cat
        save_memory(memory)
        return f"Forgotten: {category}/{key}"

    return f"Not found: {category}/{key}"

forget_memory = forget


# ── Memoria di sessione ────────────────────────────────────────────────────────

_SESSION_MAX = 3   # limite di sicurezza per le sessioni archiviate


def save_session_summary(
    summary: str,
    language: str = "",
    workspace_state: dict | None = None,

) -> None:
    """Aggiunge un riassunto di 1-2 frasi a long_term.json['sessions'] e aggiorna l'Active Workspace State."""
    summary = (summary or "").strip()
    if not summary and not workspace_state:
        return

    try:
        memory   = load_memory()
        sessions = memory.get("sessions", [])
        if not isinstance(sessions, list):
            sessions = []

        today = datetime.now().strftime("%Y-%m-%d")
        if summary:
            entry: dict = {
                "date":    today,
                "summary": summary[:280],

            }
            if language:
                entry["language"] = language

            sessions.append(entry)
            memory["sessions"] = sessions[-_SESSION_MAX:]

        ws = memory.get("workspace_state", {})
        if not isinstance(ws, dict):
            ws = {}

        if isinstance(workspace_state, dict):
            for k in ("active_project", "last_task", "next_step", "summary"):
                val = str(workspace_state.get(k, "") or "").strip()
                if val:
                    ws[k] = {"value": _truncate_value(val), "updated": today}

        if summary:
            ws["summary"] = {"value": _truncate_value(summary[:260]), "updated": today}

        memory["workspace_state"] = ws

        projects = memory.get("projects", {})
        if not isinstance(projects, dict):
            projects = {}

        proj_str = _entry_value(ws.get("active_project"))
        task_str = _entry_value(ws.get("last_task"))
        next_str = _entry_value(ws.get("next_step"))
        compact_parts = [
            f"Progetto: {proj_str}" if proj_str else "",
            f"Ultimo task/file: {task_str}" if task_str else "",
            f"Prossimo step: {next_str}" if next_str else "",

        ]
        compact_ws = " | ".join(p for p in compact_parts if p) or summary[:260]
        if compact_ws:
            projects["active_workspace_state"] = {
                "value":   _truncate_value(compact_ws),
                "updated": today,

            }
            memory["projects"] = projects

        save_memory(memory)
        print(f"[Memory] 📝 Session & Workspace State saved ({today}): {(summary or compact_ws)[:60]}…")

    except Exception as e:
        print(f"[Memory] ⚠️ save_session_summary error: {e}")


def pop_last_session() -> dict | None:
    """
    Return AND remove the most recent session entry (atomically, updating cache & semantic index).
    """
    with _lock:
        if not MEMORY_PATH.exists():
            return None
        try:
            memory = load_memory()
            sessions = memory.get("sessions", [])
            if not isinstance(sessions, list) or not sessions:
                return None
            entry = sessions.pop()
            memory["sessions"] = sessions
            save_memory(memory)
            return entry
        except Exception as e:
            print(f"[Memory] ⚠️ pop_last_session error: {e}")
            return None
