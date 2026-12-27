import os
from pathlib import Path
from typing import List


def _default_personas_dir() -> Path:
    repo_dir = Path(__file__).resolve().parent.parent / "config" / "personas"
    if repo_dir.exists():
        return repo_dir
    return Path("config/personas")


def _sanitize_name(name: str) -> str:
    raw = str(name or "").strip().lower()
    return "".join(ch for ch in raw if ch.isalnum() or ch in ("_", "-"))


class PersonaLoader:
    """
    Carica i file di personalità da config/personas/*.md.
    Se la persona richiesta non esiste, ricade in sicurezza su 'octavia' o stringa vuota.
    """

    def __init__(self, personas_dir: str | Path | None = None, default_persona: str = "octavia"):
        self.personas_dir = Path(personas_dir) if personas_dir is not None else _default_personas_dir()
        self.default_persona = _sanitize_name(default_persona) or "octavia"
        env_persona = _sanitize_name(os.getenv("OCTAVIA_PERSONA", self.default_persona))
        self._active_persona = env_persona or self.default_persona

    @property
    def active_persona(self) -> str:
        return self._active_persona

    def _safe_persona_path(self, name: str) -> Path | None:
        clean = _sanitize_name(name)
        if not clean:
            return None
        base = self.personas_dir.resolve()
        candidate = (self.personas_dir / f"{clean}.md").resolve()
        try:
            candidate.relative_to(base)
        except ValueError:
            return None
        return candidate

    def list_personas(self) -> List[str]:
        if not self.personas_dir.exists():
            return []
        return sorted(p.stem.lower() for p in self.personas_dir.glob("*.md") if p.is_file())

    def set_persona(self, name: str) -> bool:
        """Cambia la persona attiva se il file .md corrispondente esiste."""
        raw = str(name or "").strip().lower()
        target = _sanitize_name(raw)
        if not target or target != raw:
            return False
        path = self._safe_persona_path(target)
        if path is not None and path.exists() and path.is_file():
            self._active_persona = target
            return True
        return False

    def load_active_prompt(self) -> str:
        """Restituisce il contenuto Markdown della persona attiva (con fallback al default)."""
        for candidate in (self._active_persona, self.default_persona):
            path = self._safe_persona_path(candidate)
            if path is not None and path.exists() and path.is_file():
                try:
                    return path.read_text(encoding="utf-8").strip()
                except Exception as err:
                    print(f"[PersonaLoader] Errore lettura {path}: {err}")
        return ""


# Istanza globale condivisa
persona_loader = PersonaLoader()
