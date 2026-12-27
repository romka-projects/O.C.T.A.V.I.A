"""
ui_components/main_window/vault_controller.py — Controller dedicato per comandi Vault, schede contatto e visualizzazione HUD contatti.
"""
from __future__ import annotations

from ui_components.main_window._shared import *  # noqa: F401, F403


class VaultCommandControllerMixin:
    """Controller dedicato per comandi Vault, schede contatto e visualizzazione HUD contatti."""

    def show_contact_by_name(self, name: str) -> bool:
        """Carica e apre la scheda HUD di un contatto specifico già presente nel Vault o di Romano."""
        clean_name = (name or "").strip()
        if not clean_name:
            return False

        if clean_name.lower() in ("romano", "romka", "me", "architetto", "sviluppatore"):
            self.show_contact_hud()
            return True

        from core.contact_manager import ContactManager
        manager = getattr(self, "contact_manager", None) or ContactManager()
        data = manager.get_contact_data(clean_name)
        if not data:
            return False

        contact_name = data.get("nome") or data.get("name") or clean_name.title()
        role = data.get("relazione") or "Contatto archiviato nel Vault"
        location = data.get("città") or data.get("details", {}).get("Città / Luogo") or "Settore non specificato"
        details = data.get("details") or {}
        comments = data.get("comments") or "Nessuna nota personale presente nel registro."
        if not details:
            details = {
                "RELAZIONE": role,
                "STATUS": "Archiviato nel Vault",
                "AGGIORNAMENTO": data.get("ultimo_aggiornamento", "Registrato")
            }
        avatar = data.get("avatar_path")
        self.show_contact_hud(name=contact_name, role=role, location=location, details=details, comments=comments, avatar_path=avatar)
        return True

    def list_vault_contacts_summary(self) -> list[str]:
        """Restituisce l'elenco dei contatti presenti nel Vault oltre a Romano."""
        from core.contact_manager import ContactManager
        manager = getattr(self, "contact_manager", None) or ContactManager()
        return manager.list_contacts()

    def process_vault_command(self, text: str) -> bool:
        """Intercetta e gestisce in sicurezza i comandi vocali e scritti del Vault."""
        try:
            import re
            from core.contact_manager import ContactManager
            from edge_voice_manager import OctaviaVoice
            cleaned = (text or "").lower().strip()
            manager = getattr(self, "contact_manager", None) or ContactManager()
            # 1. Comando: "crea scheda per [nome]" o "nuova scheda [nome]"
            match_create = re.search(r'(?:crea scheda|nuova scheda)(?:\s+per)?\s+(.+)', cleaned)
            if match_create:
                name = match_create.group(1).strip().capitalize()
                file_path = manager.create_or_get_contact(name)
                try:
                    OctaviaVoice.speak(f"Scheda per {name} creata e pronta nel Vault, Romano.")
                except Exception as ve:
                    print(f"[Voice Error] {ve}")
                self.write_log(f"SYS: [Vault] Scheda per {name} catalogata ({file_path.name})")
                return True

            # 2. Comando: "modifica scheda [nome]" / "apri editor [nome]"
            match_edit = re.search(r'(?:modifica|edita|aggiorna)\s+(?:la\s+)?scheda\s+(?:di\s+)?([a-zA-Z0-9_\s]+)', cleaned)
            if match_edit:
                target_name = match_edit.group(1).strip()
                if self.show_contact_by_name(target_name):
                    try:
                        OctaviaVoice.speak(f"Apro il pannello di modifica per la scheda di {target_name.capitalize()}, Romano.")
                    except Exception:
                        pass
                    if getattr(self, "_contact_hud_window", None) is not None:
                        self._contact_hud_window.open_editor()
                    self.write_log(f"SYS: [Vault] Editor aperto per {target_name.capitalize()}.")
                    return True

            # 3. Comando: "apri file scheda [nome]" / "apri markdown [nome]"
            match_open_file = re.search(r'(?:apri\s+file(?:\s+scheda)?|apri\s+markdown)\s+(?:di\s+)?([a-zA-Z0-9_\s]+)', cleaned)
            if match_open_file:
                target_name = match_open_file.group(1).strip()
                p = manager.get_contact_filepath(target_name)
                if p and p.exists():
                    import os
                    os.startfile(str(p.resolve()))
                    try:
                        OctaviaVoice.speak(f"Apro il file Markdown di {target_name.capitalize()} nell'editor, Romano.")
                    except Exception:
                        pass
                    self.write_log(f"SYS: [Vault] File {p.name} aperto nell'editor di sistema.")
                    return True
                else:
                    self.write_log(f"SYS: [Vault] Nessun file trovato per {target_name.capitalize()}.")
                    return True

            # 4. Comando rapido per aggiornare un singolo campo: "aggiorna [nome] [campo]: [valore]" o "modifica [nome] [campo]: [valore]"
            match_quick_update = re.search(r'(?:aggiorna|imposta|modifica)\s+([a-zA-Z0-9_]+)\s+([a-zA-Z0-9_/\s]+):\s*(.+)', text.strip(), re.IGNORECASE)
            if match_quick_update:
                p_name = match_quick_update.group(1).strip()
                f_name = match_quick_update.group(2).strip()
                f_val = match_quick_update.group(3).strip()
                if manager.update_contact_field(p_name, f_name, f_val):
                    try:
                        OctaviaVoice.speak(f"Ho aggiornato il campo {f_name} per {p_name.capitalize()} nel Vault, Romano.")
                    except Exception:
                        pass
                    self.write_log(f"SYS: [Vault] Aggiornato {p_name.capitalize()} -> {f_name}: {f_val}")
                    # Se la scheda è attualmente aperta a video, ricaricala
                    if getattr(self, "_contact_hud_window", None) is not None and getattr(self._contact_hud_window, "contact_name", "").lower() == p_name.lower():
                        self.show_contact_by_name(p_name)
                    return True

            # 5. Comando: "elenco schede" / "lista schede" / "quali schede ci sono"
            list_triggers = ["elenco schede", "lista schede", "tutte le schede", "elenco contatti", "lista contatti", "quali schede ci sono", "mostrami tutti i contatti", "schede salvate"]
            if any(k in cleaned for k in list_triggers):
                contacts = self.list_vault_contacts_summary()
                all_names = ["Romano (Romka)"] + contacts
                nomi_str = ", ".join(all_names)
                msg_vocale = f"Nel Vault sono presenti {len(all_names)} schede: {nomi_str}. Quale desideri consultare, Romano?"
                try:
                    OctaviaVoice.speak(msg_vocale)
                except Exception:
                    pass
                self.write_log(f"SYS: [Vault Database] Schede registrate: {nomi_str}")
                return True

            # 3. Comando: "apri scheda di [nome]" o "scheda [nome]" (per contatti già creati)
            match_single = re.search(r'(?:mostra(?:mi)?|apri)\s+(?:la\s+)?scheda\s+(?:di\s+|per\s+)?([a-zA-Z0-9_\s]+)', cleaned)
            if not match_single:
                match_single = re.search(r'^scheda\s+(?:di\s+)?([a-zA-Z0-9_\s]+)', cleaned)

            if match_single:
                target_name = match_single.group(1).strip()
                if target_name not in ("contatti", "schede", "generale", ""):
                    if self.show_contact_by_name(target_name):
                        try:
                            OctaviaVoice.speak(f"Apro subito la scheda di {target_name.capitalize()}, Romano.")
                        except Exception:
                            pass
                        self.write_log(f"SYS: [Vault] Scheda profilo di {target_name.capitalize()} aperta a video.")
                        return True
                    else:
                        msg_not_found = f"Non ho trovato alcuna scheda per {target_name.capitalize()} nel Vault, Romano. Puoi crearla dicendo: crea scheda per {target_name.capitalize()}."
                        try:
                            OctaviaVoice.speak(msg_not_found)
                        except Exception:
                            pass
                        self.write_log(f"SYS: [Vault] {msg_not_found}")
                        return True

            # 4. Comando vocale per aprire TUTTE le schede a griglia
            if any(cmd in cleaned for cmd in ["mostrami tutte le schede", "apri tutte le schede", "mostra tutti i contatti", "tutte le schede", "schede a griglia", "disponi schede"]):
                try:
                    OctaviaVoice.speak("Dispongo tutte le schede dei contatti sullo schermo, Romano.")
                except Exception as ve:
                    print(f"[Voice Error] {ve}")

                # Chiama la funzione a griglia
                self.show_all_contact_huds()
                return True

            # 5. Comando generico: "mostrami le schede" o "apri contatti" (scheda singola / HUD principale)
            if any(k in cleaned for k in ["mostrami le schede", "apri le schede", "apri contatti", "mostrami i contatti", "apri i contatti", "schede", "contatti"]):
                try:
                    OctaviaVoice.speak("Apro subito il database delle schede contatto, Romano.")
                except Exception as ve:
                    print(f"[Voice Error] {ve}")
                self.show_contact_hud()
                return True

        except Exception as e:
            print(f"[Vault Command Error] Impossibile processare il comando: {e}")
            self.write_log(f"SYS: [Vault Command Error] {e}")

        return False

    def handle_command(self, text: str) -> bool:
        """Elabora i comandi vocali e testuali per Octavia (inclusa apertura a griglia)."""
        return self.process_vault_command(text)

    def handle_user_command(self, text: str):
        return self.process_vault_command(text)

    def handle_voice_command(self, text: str):
        return self.process_vault_command(text)

    def create_contact_vault_sheet(self, name: str) -> str:
        """Crea una nuova scheda Markdown nel Vault, cercando eventuali dati pregressi."""
        from core.contact_manager import ContactManager
        cm = getattr(self, "contact_manager", None)
        if cm is None:
            cm = ContactManager()
            self.contact_manager = cm
        file_path = cm.create_or_get_contact(name)
        return f"File {file_path.name} catalogato con successo nel Vault."

    def search_existing_memory_for_person(self, name: str) -> dict:
        """Cerca nei file di memoria o nel database se ci sono informazioni su questa persona."""
        from pathlib import Path
        found_data = {}
        vault_root = Path("memory/vault")
        if not vault_root.exists():
            return found_data

        for md_file in vault_root.glob("**/*.md"):
            try:
                text = md_file.read_text(encoding="utf-8")
                if name.lower() in text.lower():
                    found_data['note'] = f"Menzioni trovate nell'archivio ({md_file.name})."
            except Exception:
                pass
        return found_data

    def _do_show_contact_hud_main_thread(self, name: str, role: str, location: object, details: dict, comments: str, avatar_path: str):
        """Slot eseguito RIGOROSAMENTE sul Main Thread della GUI Qt per visualizzare la scheda senza crash o invisibilità."""
        try:
            from ui_components.contact_hud_widget import ContactHUDWidget
            if getattr(self, "_contact_hud_window", None) is not None:
                try:
                    self._contact_hud_window.close()
                except Exception:
                    pass

            self._contact_hud_window = ContactHUDWidget(
                name=name,
                role=role,
                location=location,
                details=details,
                comments=comments,
                avatar_path=avatar_path if avatar_path else None,
                parent=None
            )
            # Centra l'HUD sullo schermo primario
            try:
                screen_geom = QApplication.primaryScreen().availableGeometry()
                x = max(0, (screen_geom.width() - self._contact_hud_window.width()) // 2)
                y = max(0, (screen_geom.height() - self._contact_hud_window.height()) // 2)
                self._contact_hud_window.move(x, y)
            except Exception:
                pass

            self._contact_hud_window.show()
            self._contact_hud_window.raise_()
            self._contact_hud_window.activateWindow()
        except Exception as e:
            print(f"[HUD Error] Impossibile visualizzare la scheda nel main thread: {e}")
            self.write_log(f"SYS: [HUD Error] {e}")

    def show_contact_hud(self, name: str = None, role: str = None, location: object = None, details: dict = None, comments: str = None, avatar_path: str = None):
        """Prepara tutti i dati completi leggendo dal Vault con supporto a indirizzi multipli e molteplici località."""
        try:
            from core.contact_manager import ContactManager
            manager = getattr(self, "contact_manager", None) or ContactManager()
            if not name or name.strip().lower() in ("romano", "romka", "me"):
                # Cerca prima la scheda reale salvata nel Vault per Romano
                vault_data = manager.get_contact_data("romano") or manager.get_contact_data("romano_(romka)")
                if vault_data:
                    name = vault_data.get("nome") or vault_data.get("name") or "Romano (Romka)"
                    role = role or vault_data.get("relazione") or "Architetto di sistema"
                    location = location or vault_data.get("città") or "Napoli, Sorrento, Campobasso"
                    details = details or dict(vault_data.get("details", {}))
                    comments = comments or vault_data.get("comments", "")
                    avatar_path = avatar_path or vault_data.get("avatar_path")
                else:
                    name = "Romano"
                    role = role or "Utente Principale"
                    location = location or ["Base Locale"]
                    details = details or {
                        "ROLE": "Utente Principale O.C.T.A.V.I.A.",
                        "NOTE": "Aggiungi i dettagli personali nella scheda del Vault.",
                    }
                    comments = comments or "Profilo principale caricato dal Vault."
            else:
                if not details:
                    details = {}
                if not role:
                    role = "Contatto registrato nel Vault di Octavia"
                if not location:
                    location = "Non specificata"
                if not comments:
                    comments = "Nessun commento archiviato."

            if isinstance(details, dict):
                details.pop("STACK", None)
                details.pop("stack", None)

            # Emette il segnale per l'esecuzione sicura sul thread principale della GUI
            self._show_contact_hud_sig.emit(str(name), str(role), location, details, str(comments), str(avatar_path or ""))
        except Exception as e:
            print(f"[HUD Error] Impossibile preparare l'apertura del pannello: {e}")
            self.write_log(f"SYS: [HUD Error] {e}")

    def show_all_contact_huds(self):
        """Scansiona il Vault, ordina i contatti alfabeticamente e li dispone a griglia sullo schermo."""
        try:
            from edge_voice_manager import OctaviaVoice
            OctaviaVoice.speak("Apro tutte le schede contatto dal Vault disponendole a griglia, Romano.")
        except Exception:
            pass
        self._show_all_contact_huds_sig.emit()

    def show_all_contacts_hud(self):
        """Alias per show_all_contact_huds."""
        self.show_all_contact_huds()

    def _do_show_all_contact_huds_main_thread(self):
        """Esegue sul main thread Qt la scansione e la disposizione a griglia delle schede del Vault."""
        from pathlib import Path
        from ui_components.contact_hud_widget import ContactHUDWidget
        from core.contact_manager import ContactManager
        from PyQt6.QtCore import Qt
        from memory.config_manager import get_base_dir
        conoscenti_dir = get_base_dir() / "memory" / "vault" / "relazioni" / "conoscenti"
        if not conoscenti_dir.exists():
            print("[Vault] Cartella conoscenti non trovata.")
            self.write_log("SYS: [Vault] Cartella conoscenti non trovata.")
            return

        # Trova tutti i file .md dei contatti (escludendo eventuali cartelle come 'avatar')
        md_files = sorted([f for f in conoscenti_dir.glob("*.md") if f.is_file()])
        if not md_files:
            print("[Vault] Nessuna scheda contatto trovata.")
            self.write_log("SYS: [Vault] Nessuna scheda contatto trovata.")
            return

        # Inizializza o ripulisce la lista dei pannelli attivi
        if hasattr(self, "_active_huds") and self._active_huds:
            for old_hud in self._active_huds:
                try:
                    old_hud.close()
                except Exception:
                    pass
            self._active_huds.clear()
        else:
            self._active_huds = []

        cm = ContactManager()
        # Parametri geometrici per la griglia HUD sullo schermo
        try:
            screen_geom = QApplication.primaryScreen().availableGeometry()
            scr_w = screen_geom.width()
            scr_h = screen_geom.height()
        except Exception:
            scr_w, scr_h = 1920, 1080

        start_x = 50   # Posizione iniziale X (in alto a sinistra)
        start_y = 50   # Posizione iniziale Y
        width_offset = 740   # Spaziatura orizzontale tra una scheda e l'altra (larghezza widget + margine)
        height_offset = 470  # Spaziatura verticale tra le righe (altezza widget + margine)
        max_per_row = max(1, (scr_w - start_x) // width_offset) or 3
        current_x = start_x
        current_y = start_y
        index = 0
        for file_path in md_files:
            # Legge i dati reali dal file Markdown del Vault
            c_data = cm.get_contact_data(file_path.stem) or {}
            contact_name = c_data.get("nome") or c_data.get("name") or file_path.stem.replace("_", " ").title()
            role = c_data.get("relazione") or "Contatto catalogato nel Vault"
            location = c_data.get("città") or "Napoli, Italy"
            details = c_data.get("details") or {
                "STATUS": "VAULT RECORD",
                "FILE": file_path.name
            }
            comments = c_data.get("comments") or "Scheda caricata automaticamente dal sistema."
            avatar = c_data.get("avatar_path")
            # Crea il widget HUD
            hud_panel = ContactHUDWidget(
                name=contact_name,
                role=role,
                location=location,
                details=details,
                comments=comments,
                avatar_path=avatar
            )
            # Imposta i flag per renderla una finestra indipendente in primo piano
            frameless = getattr(Qt.WindowType, "FramelessWindowHint", Qt.FramelessWindowHint)
            stays_on_top = getattr(Qt.WindowType, "WindowStaysOnTopHint", Qt.WindowStaysOnTopHint)
            window_flag = getattr(Qt.WindowType, "Window", Qt.Window)
            hud_panel.setWindowFlags(window_flag | stays_on_top | frameless)
            translucent = getattr(Qt.WidgetAttribute, "WA_TranslucentBackground", Qt.WA_TranslucentBackground)
            hud_panel.setAttribute(translucent, True)
            # Posiziona la finestra a griglia (da alto-sinistra verso basso-destra)
            hud_panel.move(current_x, current_y)
            hud_panel.show()
            hud_panel.raise_()
            # Salva il riferimento per evitare che il Garbage Collector di Python la chiuda
            self._active_huds.append(hud_panel)
            # Aggiorna le coordinate per la scheda successiva
            index += 1
            if index % max_per_row == 0:
                current_x = start_x
                current_y += height_offset
            else:
                current_x += width_offset

        print(f"[Vault] Aperte e disposte {len(md_files)} schede in ordine alfabetico.")
        self.write_log(f"SYS: [Vault] Aperte e disposte {len(md_files)} schede a griglia in ordine alfabetico.")

    def show_contact_hud_panel(self, name: str = "Romano", role: str = None, location: str = None, details: dict = None, avatar_path: str = None):
        """Carica i dati e mostra la scheda olografica HUD del contatto (thread-safe via segnale Qt)."""
        return self.show_contact_hud(
            name=name,
            role=role,
            location=location,
            details=details,
            avatar_path=avatar_path,
        )
