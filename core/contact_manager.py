from __future__ import annotations

import re
import time
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None


class ContactManager:
    def __init__(self, vault_path: str = "memory/vault"):
        self.vault_dir = Path(vault_path) / "relazioni" / "conoscenti"
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        (self.vault_dir / "avatar").mkdir(parents=True, exist_ok=True)

    def _safe_contact_stem(self, name: str) -> str:
        """Sanitizza il nome del contatto impedendo path traversal e caratteri illegali."""
        raw = (name or "").lower().strip().replace(" ", "_")
        raw = raw.replace("/", "_").replace("\\", "_").replace("..", "_")
        cleaned = re.sub(r"[^a-z0-9_()\-àèéìòù]", "_", raw)
        cleaned = re.sub(r"_+", "_", cleaned).strip("._")
        return cleaned or "contatto"

    def _safe_contact_path(self, stem: str) -> Path:
        base = self.vault_dir.resolve()
        candidate = (self.vault_dir / f"{stem}.md").resolve()
        if not candidate.is_relative_to(base):
            raise ValueError(f"Percorso contatto fuori dal Vault: {stem}")
        return candidate

    def create_or_get_contact(self, name: str) -> Path:
        """Crea una nuova scheda pulita e strutturata per il contatto."""
        sanitized_name = self._safe_contact_stem(name)
        file_path = self._safe_contact_path(sanitized_name)

        if file_path.exists():
            return file_path

        # Modulo della scheda pulito e senza metadati indesiderati
        content = f"""---
nome: "{name.capitalize()}"
relazione: "Amico / Conoscente"
---

# Scheda Contatto: {name.capitalize()}

## 📋 Dati Personali & Contatti
- **Telefono / Cellulare**: 
  - Primario: 
  - Altro: 
- **Instagram**: 
- **Email**: 
  - Personale: 
  - Lavoro: 
- **Indirizzo di casa**: 
  - Residenza: 
  - Altro: 
- **Città / Luogo**: 

## 💬 Commenti & Note Personali
- 
"""
        file_path.write_text(content, encoding="utf-8")
        return file_path

    def _search_memory_for_data(self, name: str) -> dict:
        """Scansiona il Vault alla ricerca di informazioni già menzionate sulla persona."""
        found = {}
        parent_vault = self.vault_dir.parent.parent
        if not parent_vault.exists():
            return found

        for md_file in parent_vault.glob("**/*.md"):
            if md_file.name == f"{name.lower()}.md":
                continue
            try:
                text = md_file.read_text(encoding="utf-8")
                if name.lower() in text.lower():
                    found['note'] = f"Riferimenti trovati nell'archivio storico ({md_file.name})."
            except Exception:
                pass
        return found

    def get_contact_filepath(self, name: str) -> Path | None:
        """Restituisce il percorso del file Markdown del contatto se esiste."""
        if not (name or "").strip():
            return None
        sanitized_name = self._safe_contact_stem(name)
        try:
            p = self._safe_contact_path(sanitized_name)
        except ValueError:
            return None
        if p.exists():
            return p
        if sanitized_name in ("romano", "romka", "romano_(romka)", "romano_romka", "me"):
            for alt in ("romano_(romka).md", "romano.md", "romka.md"):
                alt_p = self.vault_dir / alt
                if alt_p.exists():
                    return alt_p
        for md_f in self.vault_dir.glob("*.md"):
            stem = md_f.stem.lower()
            if sanitized_name and (sanitized_name in stem or stem in sanitized_name):
                return md_f
        return None

    def get_contact_data(self, name: str) -> dict | None:
        """Legge ed estrae i dettagli anagrafici e le note dal file Markdown del contatto."""
        file_path = self.get_contact_filepath(name)
        if not file_path or not file_path.exists():
            return None

        try:
            content = file_path.read_text(encoding="utf-8")
            data = {"name": name.capitalize(), "raw_path": str(file_path), "details": {}}

            # Estrazione frontmatter YAML
            fm_match = re.search(r"^---\s*\n(.*?)\n---", content, re.DOTALL)
            if fm_match and yaml:
                try:
                    fm_data = yaml.safe_load(fm_match.group(1))
                    if isinstance(fm_data, dict):
                        data.update(fm_data)
                except Exception:
                    pass

            # Estrazione avatar
            avatar_match = re.search(r"!\[Avatar\]\((.*?)\)", content)
            if avatar_match:
                avatar_rel = avatar_match.group(1)
                avatar_full = (self.vault_dir / avatar_rel).resolve()
                if avatar_full.exists():
                    data["avatar_path"] = str(avatar_full)

            # Estrazione campi chiave-valore
            details = {}
            alias_map = {
                "lavoro / università": "LAVORO",
                "città / luogo": "CITTÀ",
                "compleanno / età": "COMPLEANNO",
                "stato sentimentale": "RELATIONSHIP",
                "relazione sentimentale": "RELATIONSHIP",
                "relazione": "RELATIONSHIP",
                "partner": "RELATIONSHIP",
                "fidanzato": "RELATIONSHIP",
                "fidanzata": "RELATIONSHIP",
                "tratti caratteriali": "CARATTERE",
                "tratti caraterili": "CARATTERE",
                "carattere": "CARATTERE",
                "personalità": "CARATTERE",
                "personalita": "CARATTERE",
                "tratti": "CARATTERE",
                "traits": "CARATTERE",
                "hobby / passioni": "HOBBY",
                "preferenze / curiosità": "NOTE",
                "contatti / social": "SOCIAL",
                "instagram": "INSTAGRAM",
                "telefono / cellulare": "TELEFONO",
                "email": "EMAIL",
                "indirizzo di casa": "INDIRIZZO"
            }
            # Sostituisce i break HTML della tabella per consentire il parsing lineare di tutti i campi
            normalized_content = content.replace("<br/>", "\n").replace("<br>", "\n")
            current_parent = None

            for line in normalized_content.splitlines():
                clean = line.strip()
                if clean.startswith("- **") and "**:" in clean:
                    parts = clean[4:].split("**:", 1)
                    if len(parts) == 2:
                        k = parts[0].strip()
                        v = parts[1].strip()
                        current_parent = k
                        if v and v != "Da aggiungere":
                            details[k] = v
                            details[k.upper()] = v
                            norm_k = alias_map.get(k.lower())
                            if norm_k:
                                details[norm_k] = v
                elif clean.startswith("- ") and ":" in clean and current_parent and (line.startswith("  ") or line.startswith("\t")):
                    sub_parts = clean[2:].split(":", 1)
                    if len(sub_parts) == 2:
                        sub_k = sub_parts[0].strip()
                        sub_v = sub_parts[1].strip()
                        if sub_v and sub_v != "Da aggiungere":
                            composite_k = f"{current_parent} ({sub_k})"
                            details[composite_k] = sub_v
                            # Normalizza chiavi comuni per HUD
                            if any(w in current_parent.lower() for w in ("telefono", "cellulare", "phone")):
                                if "primario" in sub_k.lower():
                                    details["PHONE"] = sub_v
                                details[f"PHONE ({sub_k.upper()})"] = sub_v
                            elif any(w in current_parent.lower() for w in ("indirizzo", "address", "casa")):
                                if "residenza" in sub_k.lower():
                                    details["ADDRESS"] = sub_v
                                details[f"ADDRESS ({sub_k.upper()})"] = sub_v
                            elif "email" in current_parent.lower():
                                if "personale" in sub_k.lower():
                                    details["EMAIL"] = sub_v
                                details[f"EMAIL ({sub_k.upper()})"] = sub_v
                elif clean.startswith("## ") or not clean.startswith("-"):
                    current_parent = None

            # Estrazione commenti personali
            comments_match = re.search(r"## 💬 (?:Commenti & Note Personali|Note, Commenti & Interazioni)\s*\n(.*?)(?:\Z|\n##)", content, re.DOTALL)
            if comments_match:
                comm_text = comments_match.group(1).strip()
                # Pulisci prefissi comuni di timestamp o elenco puntato vuoto
                clean_lines = []
                for line in comm_text.splitlines():
                    cl = line.strip()
                    if cl.startswith("- **[") and "]:" in cl:
                        cl = cl.split("]:", 1)[1].strip()
                    elif cl.startswith("- "):
                        cl = cl[2:].strip()
                    if cl:
                        clean_lines.append(cl)
                data["comments"] = "\n".join(clean_lines).strip()
            else:
                data["comments"] = ""

            # Rimuove sempre STACK per tutte le schede
            details.pop("STACK", None)
            details.pop("stack", None)

            data["città"] = details.get("CITTÀ") or details.get("Città / Luogo") or data.get("città")
            data["relazione"] = data.get("relazione") or details.get("ROLE") or details.get("LAVORO")
            data["details"] = details
            return data
        except Exception:
            return None

    def list_contacts(self) -> list[str]:
        """Restituisce l'elenco dei nomi di tutte le schede contatto presenti nel Vault."""
        names = []
        if not self.vault_dir.exists():
            return names
        for md_file in sorted(self.vault_dir.glob("*.md")):
            raw_name = md_file.stem.replace("_", " ").title()
            names.append(raw_name)
        return names

    def save_contact_data(self, name: str, role: str = None, location: str = None, details: dict = None, comments: str = None, avatar_path: str = None) -> bool:
        """Salva o aggiorna i dati del contatto direttamente nel file Markdown del Vault."""
        file_path = self.get_contact_filepath(name)
        if not file_path:
            sanitized_name = self._safe_contact_stem(name)
            file_path = self._safe_contact_path(sanitized_name)
        else:
            sanitized_name = file_path.stem

        timestamp = time.strftime("%Y-%m-%d")

        current = self.get_contact_data(name) or {}
        created_at = current.get("data_creazione", timestamp)
        relazione = role or current.get("relazione", "Conoscente / Amico")

        if details is None:
            details = current.get("details", {})
        if comments is None:
            comments = current.get("comments", "Nessuna nota personale presente nel registro.")

        dt = dict(details) if details else {}
        dt.pop("STACK", None)
        dt.pop("stack", None)
        compleanno = dt.get("COMPLEANNO") or dt.get("Compleanno / Età") or dt.get("compleanno") or "Da aggiungere"
        rel_status = (
            dt.get("RELATIONSHIP")
            or dt.get("RELATIONSHIP STATUS")
            or dt.get("STATO SENTIMENTALE")
            or dt.get("stato sentimentale")
            or dt.get("RELAZIONE_SENTIMENTALE")
            or dt.get("RELAZIONE")
            or dt.get("PARTNER")
            or dt.get("FIDANZATO")
            or dt.get("FIDANZATA")
            or "Da aggiungere"
        )
        carattere = (
            dt.get("CARATTERE")
            or dt.get("TRATTI CARATTERIALI")
            or dt.get("Tratti Caratteriali")
            or dt.get("tratti caratteriali")
            or dt.get("PERSONALITÀ")
            or dt.get("personalità")
            or dt.get("personalita")
            or dt.get("TRATTI")
            or dt.get("tratti")
            or dt.get("TRAITS")
            or "Da aggiungere"
        )
        raw_citta = location or dt.get("CITTÀ") or dt.get("Città / Luogo") or dt.get("città") or "Da aggiungere"
        if isinstance(raw_citta, (list, tuple)):
            citta = " // ".join(str(c) for c in raw_citta if c)
        else:
            citta = str(raw_citta)

        social = dt.get("SOCIAL") or dt.get("Contatti / Social") or dt.get("social") or "Da aggiungere"
        lavoro = dt.get("LAVORO") or dt.get("Lavoro / Università") or dt.get("ROLE") or dt.get("lavoro") or "Da aggiungere"
        hobby = dt.get("HOBBY") or dt.get("Hobby / Passioni") or dt.get("INTERESTS") or dt.get("hobby") or "Da aggiungere"
        note = dt.get("NOTE") or dt.get("Preferenze / Curiosità") or dt.get("note") or "Da aggiungere"

        known_keys = {
            "COMPLEANNO", "Compleanno / Età", "compleanno", 
            "RELATIONSHIP", "RELATIONSHIP STATUS", "STATO SENTIMENTALE", "stato sentimentale", "PARTNER", "FIDANZATO", "FIDANZATA", "RELAZIONE_SENTIMENTALE", "RELAZIONE",
            "CARATTERE", "TRATTI CARATTERIALI", "Tratti Caratteriali", "tratti caratteriali", "tratti caraterili", "PERSONALITÀ", "personalità", "personalita", "TRATTI", "tratti", "TRAITS",
            "CITTÀ", "Città / Luogo", "città", 
            "SOCIAL", "Contatti / Social", "social", "INSTAGRAM", "Instagram",
            "LAVORO", "Lavoro / Università", "lavoro", "ROLE", 
            "HOBBY", "Hobby / Passioni", "INTERESTS", "hobby", 
            "NOTE", "Preferenze / Curiosità", "note",
            "PHONE", "TELEFONO", "Telefono / Cellulare", "PHONE (PRIMARIO)", "PHONE (ALTRO)", "TELEFONO (PRIMARIO)", "TELEFONO (ALTRO)",
            "EMAIL", "Email", "EMAIL (PERSONALE)", "EMAIL (LAVORO)",
            "ADDRESS", "INDIRIZZO", "Indirizzo di casa", "ADDRESS (RESIDENZA)", "ADDRESS (ALTRO)", "INDIRIZZO (RESIDENZA)", "INDIRIZZO (ALTRO)",
            "STACK", "stack"
        }
        extra_lines = []
        for k, v in dt.items():
            if k not in known_keys and v:
                if isinstance(v, (list, tuple)):
                    for idx, item in enumerate(v, 1):
                        extra_lines.append(f"- **{k.upper()} #{idx}**: {item}")
                else:
                    extra_lines.append(f"- **{k.upper()}**: {v}")

        extra_text = "\n".join(extra_lines)
        if extra_text:
            extra_text = "\n" + extra_text

        avatar_line = ""
        avatar_file = f"avatar/{sanitized_name}.png"
        if avatar_path and Path(avatar_path).exists():
            avatar_file = avatar_path
            avatar_line = f"![Avatar]({avatar_file})\n\n"
        elif (self.vault_dir / f"avatar/{sanitized_name}.png").exists():
            avatar_line = f"![Avatar](avatar/{sanitized_name}.png)\n\n"

        phone_prim = dt.get("PHONE (PRIMARIO)") or dt.get("TELEFONO (PRIMARIO)") or dt.get("PHONE") or dt.get("TELEFONO") or dt.get("Telefono / Cellulare") or ""
        phone_alt = dt.get("PHONE (ALTRO)") or dt.get("TELEFONO (ALTRO)") or ""
        instagram = dt.get("INSTAGRAM") or dt.get("Instagram") or ""
        email_pers = dt.get("EMAIL (PERSONALE)") or dt.get("EMAIL") or dt.get("Email") or ""
        email_work = dt.get("EMAIL (LAVORO)") or ""
        addr_res = dt.get("ADDRESS (RESIDENZA)") or dt.get("INDIRIZZO (RESIDENZA)") or dt.get("ADDRESS") or dt.get("INDIRIZZO") or dt.get("Indirizzo di casa") or ""
        addr_alt = dt.get("ADDRESS (ALTRO)") or dt.get("INDIRIZZO (ALTRO)") or ""

        opt_lines = []
        if compleanno and compleanno != "Da aggiungere":
            opt_lines.append(f"- **Compleanno / Età**: {compleanno}")
        if social and social != "Da aggiungere":
            opt_lines.append(f"- **Contatti / Social**: {social}")
        if rel_status and rel_status != "Da aggiungere":
            opt_lines.append(f"- **Stato Sentimentale**: {rel_status}")
        if carattere and carattere != "Da aggiungere":
            opt_lines.append(f"- **Tratti Caratteriali**: {carattere}")
        if lavoro and lavoro != "Da aggiungere":
            opt_lines.append(f"- **Lavoro / Università**: {lavoro}")
        if hobby and hobby != "Da aggiungere":
            opt_lines.append(f"- **Hobby / Passioni**: {hobby}")
        if note and note != "Da aggiungere":
            opt_lines.append(f"- **Preferenze / Curiosità**: {note}")

        opt_text = "\n".join(opt_lines)
        if opt_text:
            opt_text = "\n" + opt_text

        content = f"""---
nome: "{name.title()}"
relazione: "{relazione}"
data_creazione: "{created_at}"
---

# Scheda Contatto: {name.title()}

{avatar_line}## 📋 Dati Personali & Contatti
- **Telefono / Cellulare**: 
  - Primario: {phone_prim}
  - Altro: {phone_alt}
- **Instagram**: {instagram}
- **Email**: 
  - Personale: {email_pers}
  - Lavoro: {email_work}
- **Indirizzo di casa**: 
  - Residenza: {addr_res}
  - Altro: {addr_alt}
- **Città / Luogo**: {citta}{opt_text}{extra_text}

## 💬 Commenti & Note Personali
- {comments}
"""
        file_path.write_text(content, encoding="utf-8")
        return True

    def update_contact_field(self, name: str, field_name: str, field_val: str) -> bool:
        """Aggiorna un singolo campo (es. lavoro, hobby, città, compleanno, relazione, carattere) nel Vault."""
        data = self.get_contact_data(name)
        if not data:
            self.create_or_get_contact(name)
            data = self.get_contact_data(name) or {}

        details = dict(data.get("details", {}))
        clean_field = field_name.strip().lower()

        # Normalizzazione chiavi comuni
        if clean_field in ("relazione", "stato sentimentale", "stato_sentimentale", "partner", "fidanzato", "fidanzata"):
            details["RELATIONSHIP"] = field_val
            details["STATO SENTIMENTALE"] = field_val
        elif clean_field in ("carattere", "tratti", "tratti caratteriali", "tratti caraterili", "personalità", "personalita", "traits"):
            details["CARATTERE"] = field_val
            details["TRATTI CARATTERIALI"] = field_val
        elif clean_field in ("lavoro", "ruolo", "occupazione", "professione"):
            details["LAVORO"] = field_val
        elif clean_field in ("città", "citta", "luogo", "location"):
            details["CITTÀ"] = field_val
        elif clean_field in ("compleanno", "eta", "età", "nascita"):
            details["COMPLEANNO"] = field_val
        elif clean_field in ("hobby", "passioni", "interessi"):
            details["HOBBY"] = field_val
        elif clean_field in ("social", "contatti", "instagram", "telefono"):
            details["SOCIAL"] = field_val
        else:
            details[field_name.upper()] = field_val

        role = data.get("relazione")
        location = data.get("città")
        if clean_field in ("città", "citta", "luogo", "location"):
            location = field_val
        if clean_field in ("ruolo_vault", "tipo_relazione"):
            role = field_val

        return self.save_contact_data(name=name, role=role, location=location, details=details, avatar_path=data.get("avatar_path"))
