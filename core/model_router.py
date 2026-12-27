"""
core/model_router.py — Router LLM minimo con Gemini primario e fallback automatico su Ollama locale.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable, Optional, Tuple


class ModelRouter:
    """
    Wrapper minimo per instradare le richieste prima a Gemini (cloud)
    e fare fallback automatico su Ollama (locale) in caso di errore o offline.
    """

    def __init__(
        self,
        ollama_url: Optional[str] = None,
        ollama_model: Optional[str] = None,
        timeout_sec: float = 45.0,
        offline_mode: bool = False,
        route_sensitive_to_local: bool = True,
    ):
        self.ollama_url = (
            ollama_url
            or os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
        )
        # Puoi cambiarlo in "qwen2.5:3b", "llama3.2", "gemma2:2b", ecc.
        self.ollama_model = (
            ollama_model
            or os.getenv("OLLAMA_MODEL", "llama3.2")
        )
        self.timeout_sec = timeout_sec
        self.offline_mode = offline_mode or (
            os.getenv("OCTAVIA_OFFLINE", "").lower() in ("1", "true", "yes")
        )
        self.route_sensitive_to_local = route_sensitive_to_local

    def call_ollama_with_usage(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        model: Optional[str] = None,
        url: Optional[str] = None,
        timeout_sec: Optional[float] = None,
    ) -> Tuple[str, int, int]:
        """Esegue una chiamata HTTP sincrona verso Ollama locale restituendo `(testo, tokens_in, tokens_out)`."""
        payload = {
            "model": model or self.ollama_model,
            "prompt": prompt,
            "stream": False,
        }
        if system_prompt:
            payload["system"] = system_prompt

        data = json.dumps(payload).encode("utf-8")
        target_url = url or self.ollama_url
        req = urllib.request.Request(
            target_url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        eff_timeout = self.timeout_sec if timeout_sec is None else float(timeout_sec)
        with urllib.request.urlopen(req, timeout=eff_timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            text = str(body.get("response", "") or "").strip()
            tokens_in = int(body.get("prompt_eval_count") or 0)
            tokens_out = int(body.get("eval_count") or 0)
            return text, max(0, tokens_in), max(0, tokens_out)

    def call_ollama(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        model: Optional[str] = None,
    ) -> str:
        """Esegue una chiamata HTTP sincrona verso Ollama locale."""
        text, _, _ = self.call_ollama_with_usage(
            prompt=prompt,
            system_prompt=system_prompt,
            model=model,
        )
        return text

    def is_ollama_available(self, timeout: float = 1.5) -> bool:
        """Verifica rapidamente se il server Ollama locale risponde."""
        base = self.ollama_url.split("/api/")[0]
        try:
            with urllib.request.urlopen(f"{base}/api/tags", timeout=timeout) as resp:
                return resp.status == 200
        except Exception:
            return False

    def generate(
        self,
        prompt: str,
        gemini_fn: Callable[[], str],
        system_prompt: Optional[str] = None,
        force_offline: bool = False,
        ollama_model: Optional[str] = None,
    ) -> Tuple[str, str]:
        """
        Esegue la chiamata al modello principale (Gemini) tramite `gemini_fn`.
        In caso di errore (rete, timeout, quota) o modalità offline, fa fallback su Ollama.

        Restituisce: (testo_risposta, modello_usato) -> es. ("Ciao!", "gemini") o ("Ciao!", "ollama:llama3.2")
        """
        use_offline = force_offline or self.offline_mode

        if not use_offline and self.route_sensitive_to_local:
            from core.data_boundary import data_boundary

            has_sensitive = data_boundary.has_sensitive_data(prompt) or (
                bool(system_prompt) and data_boundary.has_sensitive_data(system_prompt or "")
            )
            if has_sensitive and self.is_ollama_available():
                print("[DataBoundary] Dati sensibili rilevati -> routing locale automatico su Ollama.")
                use_offline = True

        if not use_offline:
            try:
                response = gemini_fn()
                return response, "gemini"
            except Exception as gemini_err:
                # Log leggero: il fallback tenta subito Ollama
                print(f"[ModelRouter] Gemini non disponibile ({gemini_err}). Tentativo fallback su Ollama...")

        target_model = ollama_model or self.ollama_model
        # Fallback su Ollama locale
        try:
            response = self.call_ollama(
                prompt=prompt,
                system_prompt=system_prompt,
                model=target_model,
            )
            return response, f"ollama:{target_model}"
        except (urllib.error.URLError, TimeoutError, OSError) as ollama_err:
            raise RuntimeError(
                f"Nessun modello disponibile: Ollama non raggiungibile su {self.ollama_url} ({ollama_err})"
            ) from ollama_err


# Istanza globale condivisa
model_router = ModelRouter()
