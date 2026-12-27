import re
from dataclasses import dataclass, field
from typing import Any, List, Pattern, Tuple


@dataclass
class BoundaryScanResult:
    original_length: int
    sanitized_text: str
    findings: List[str] = field(default_factory=list)

    @property
    def has_sensitive_data(self) -> bool:
        return len(self.findings) > 0


# Pattern comuni di segreti/credenziali (senza dipendenze esterne)
_DEFAULT_PATTERNS: List[Tuple[str, Pattern[str]]] = [
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("openai_api_key", re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*\b")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    (
        "generic_secret_assignment",
        re.compile(
            r"(?i)\b(?:api_?key|secret|token|password|passwd|pwd)\s*[:=]\s*['\"]?[A-Za-z0-9\-._~+/=!@#]{8,}['\"]?"
        ),
    ),
]


class DataBoundaryScanner:
    """
    Scanner leggero per intercettare e mascherare dati sensibili
    prima dell'invio verso modelli cloud.
    """

    def __init__(self, patterns: List[Tuple[str, Pattern[str]]] | None = None):
        self._patterns = patterns if patterns is not None else _DEFAULT_PATTERNS

    def scan(self, text: str) -> List[str]:
        """Restituisce solo l'elenco delle categorie di segreti rilevate."""
        if not text:
            return []
        found: List[str] = []
        for name, pattern in self._patterns:
            if pattern.search(text):
                found.append(name)
        return found

    def has_sensitive_data(self, text: str) -> bool:
        return len(self.scan(text)) > 0

    def scan_and_redact(self, text: str, placeholder: str = "[REDACTED_SECRET]") -> BoundaryScanResult:
        """
        Maschera tutti i segreti rilevati nel testo e restituisce
        sia la versione ripulita sia l'elenco dei tipi trovati.
        """
        if not text:
            return BoundaryScanResult(original_length=0, sanitized_text="", findings=[])

        sanitized = text
        findings: List[str] = []

        for name, pattern in self._patterns:
            if pattern.search(sanitized):
                findings.append(name)
                sanitized = pattern.sub(f"{placeholder}:{name}", sanitized)

        return BoundaryScanResult(
            original_length=len(text),
            sanitized_text=sanitized,
            findings=findings,
        )

    def redact_contents(
        self,
        contents: Any,
        placeholder: str = "[REDACTED_SECRET]",
    ) -> Tuple[Any, List[str]]:
        """
        Applica `scan_and_redact` ai contenuti testuali (`str`, `list`/`tuple`, `dict` con chiave `text`)
        lasciando intatti eventuali payload binari/immagini (`inline_data`).
        """
        findings: List[str] = []

        def _merge(new_findings: List[str]) -> None:
            for item in new_findings:
                if item not in findings:
                    findings.append(item)

        if isinstance(contents, str):
            res = self.scan_and_redact(contents, placeholder=placeholder)
            _merge(res.findings)
            return res.sanitized_text, findings

        if isinstance(contents, (list, tuple)):
            out = []
            for elem in contents:
                if isinstance(elem, str):
                    res = self.scan_and_redact(elem, placeholder=placeholder)
                    _merge(res.findings)
                    out.append(res.sanitized_text)
                elif isinstance(elem, dict) and isinstance(elem.get("text"), str):
                    res = self.scan_and_redact(elem["text"], placeholder=placeholder)
                    _merge(res.findings)
                    cloned = dict(elem)
                    cloned["text"] = res.sanitized_text
                    out.append(cloned)
                else:
                    out.append(elem)
            return (tuple(out) if isinstance(contents, tuple) else out), findings

        if isinstance(contents, dict) and isinstance(contents.get("text"), str):
            res = self.scan_and_redact(contents["text"], placeholder=placeholder)
            _merge(res.findings)
            cloned = dict(contents)
            cloned["text"] = res.sanitized_text
            return cloned, findings

        return contents, findings


# Istanza globale condivisa
data_boundary = DataBoundaryScanner()
