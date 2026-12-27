"""
ui_components/stratos/voice_commentary.py — Gestione commenti vocali contestuali,
frasi d'apertura anti-ripetizione e logica di interruzione (barge-in) per S.T.R.A.T.O.S.
"""
from __future__ import annotations

import random
import time
from typing import Optional

try:
    import chess
except ImportError:
    chess = None  # type: ignore

try:
    from PyQt6.QtCore import QTimer
except ImportError:
    from PySide6.QtCore import QTimer

from edge_voice_manager import OctaviaVoice


STRATOS_VOICE_LINES = {
    "OCTAVIA_CHECK": [
        "Scacco al re, {name}. I tuoi margini di manovra sono ridotti.",
        "Il tuo sovrano è sotto tiro, {name}. Come intendi parare la minaccia?",
        "Scacco. Linea diretta sulla diagonale del tuo re.",
        "Pressione sulla casella reale, {name}. Scacco.",
        "Attenzione al re, {name}. La guardia si è aperta.",
        "Scacco. Ti conviene cercare un rifugio sicuro per il tuo sovrano.",
        "Minaccia diretta sul re, {name}. Difesa richiesta.",
        "Scacco, {name}. Ho individuato uno spiraglio nella tua struttura.",
        "Il cerchio si stringe attorno al tuo sovrano, {name}. Scacco.",
        "Scacco al re. Valuta attentamente tra fuga, parata o interposizione.",
        "Raggio d'azione puntato dritto sul tuo sovrano, {name}.",
        "Scacco. Guadagno un tempo prezioso per la mia offensiva.",
        "Il tuo re è esposto, {name}. La mia controffensiva prende slancio.",
        "Scacco al re bianco. La diagonale è sotto il mio controllo.",
        "Minaccia imminente sul sovrano, {name}. Come rispondi?",
    ],
    "USER_CHECK": [
        "Hai aperto una linea diretta verso il mio re, {name}. Buona visione tattica.",
        "Scacco al mio sovrano. Riorganizzo immediatamente la diagonale difensiva.",
        "Attacco incisivo, {name}. Devo arretrare o interporre un pezzo.",
        "Bella pressione sul mio re. Manovra di copertura in corso.",
        "Uno scacco ben calibrato, {name}. Cerco una via di fuga sicura.",
        "Pressione notevole. Il mio re è costretto a riposizionarsi.",
        "Hai trovato un varco nella mia struttura difensiva, {name}.",
        "Scacco ricevuto. Complimenti per la coordinazione d'attacco.",
        "Iniziativa brillante, {name}. Riparo il sovrano su una casella protetta.",
        "Una minaccia diretta ben costruita. Protocollo di difesa attivato.",
        "Mi costringi a una manovra di ripiego, {name}. Ottima verticalizzazione.",
        "Vedo la tua intenzione offensiva. Ritiro strategico del re.",
        "Scacco al re nero. Fai avanzare i tuoi pezzi con precisione.",
        "Il mio sovrano è sotto tiro. Ricalcolo le traiettorie di salvezza.",
        "Manovra d'attacco efficace, {name}. Metto in sicurezza la casella reale.",
    ],
    "MAJOR_CAPTURE_USER": [
        "Colpo pesante, {name}! La perdita della mia torre apre il fianco.",
        "Hai strappato un pezzo cruciale al mio schieramento. Complimenti.",
        "Donna catturata! Sposti l'ago della bilancia materiale decisamente a tuo favore.",
        "Cattura magistrale, {name}. La mia retroguardia ora è molto più vulnerabile.",
        "Hai eliminato un pilastro della mia difesa. Ottima mossa tattica.",
        "Perdo un pezzo pesante. Ora dovrò compensare con il massimo rigore posizionale.",
        "Splendida presa, {name}. Il tuo vantaggio materiale inizia a farsi sentire.",
        "Colpo micidiale alla mia struttura. Ricalcolo tutte le priorità difensive.",
        "Hai sfruttato l'inchiodatura per una cattura decisiva. Molto bravo, {name}.",
        "Una perdita notevole per il mio schieramento. Devo tentare una controffensiva.",
        "Presa eccellente, {name}. Stai dominando la colonna aperta.",
        "La mia regina è caduta. La sfida si fa tutta in salita per me, {name}.",
        "Hai sacrificato tempo ma hai incassato la mia torre. Bel colpo.",
        "Perdo il pezzo pesante. Ti riconosco una grande freddezza nel calcolo.",
        "Una cattura chirurgica, {name}. Mi costringi a una difesa serrata.",
    ],
    "MAJOR_CAPTURE_OCTAVIA": [
        "Pezzo pesante acquisito, {name}. Sbilanciamento materiale a mio favore.",
        "Cattura strategica completata. La pressione sulle tue linee aumenta.",
        "Prendo la torre. La colonna aperta passa sotto il mio controllo.",
        "La tua difesa perde un punto d'appoggio fondamentale, {name}.",
        "Presa completata. Recupero spazio e coordinazione sulla scacchiera.",
        "Ho individuato il pezzo indifeso, {name}. Vantaggio posizionale consolidato.",
        "Una cattura chiave per spezzare il tuo coordinamento difensivo.",
        "Pezzo pesante rimosso. Il centro della scacchiera si apre a mio vantaggio.",
        "Presa tattica favorevole. Devo mantenere questa precisione fino alla fine.",
        "La bilancia materiale ora pende dalla mia parte, {name}.",
        "Cattura eseguita. Fai molta attenzione alla diagonale debole.",
        "Un pezzo importante in meno per la tua retroguardia, {name}.",
        "La tua donna è catturata. La mia pressione sulla scacchiera si intensifica.",
        "Torre conquistata. Le linee di penetrazione ora sono aperte.",
        "Presa d'autorità, {name}. Sfrutto il ritardo nel tuo consolidamento.",
    ],
    "MINOR_CAPTURE": [
        "Scambio di pezzi leggeri completato, {name}.",
        "Presa al centro. La tensione si allenta leggermente sulla colonna.",
        "Semplificazione posizionale. Inizio a valutare il finale di partita.",
        "Pezzo leggero scambiato. Manteniamo un sottile equilibrio dinamico.",
        "Cattura registrata. Lo spazio di manovra si ridistribuisce.",
        "Buona replica materiale, {name}. Il centro della scacchiera resta conteso.",
        "Scambio simmetrico. La struttura dei pedoni determinerà il seguito.",
        "Un cambio calcolato, {name}. Vediamo chi dominerà la diagonale.",
        "Pezzo catturato. La posizione si evolve rapidamente.",
        "Transizione tattica in corso, {name}. Equilibrio intatto.",
        "Catturo l'alfiere. Meno pressione sulla mia diagonale.",
        "Cavallo rimosso. Riorganizzo i varchi centrali.",
        "Scambio fluido dei pezzi. Si fa largo un finale interessante.",
        "Presa tattica al centro. Entrambi cerchiamo il miglior piazzamento.",
        "Uno scambio che chiarisce la struttura dei rispettivi schieramenti.",
    ],
    "GOOD_MOVE_USER": [
        "Mossa molto pulita, {name}. Presidi le caselle chiave con precisione.",
        "Ottimo sviluppo posizionale, {name}. Mi costringi a riflettere con calma.",
        "Coordinazione eccellente tra i tuoi pezzi leggeri.",
        "Bella spinta centrale. Aumenti sensibilmente il tuo spazio di manovra.",
        "Riconosco una manovra di livello, {name}. Buona armonia su tutta la linea.",
        "Interessante scelta geometrica. Chiudi bene gli spazi alla mia manovra.",
        "Controllo solido. Stai conducendo la partita con notevole lucidità.",
        "Manovra sottile, {name}. Rendi difficile la mia espansione sull'ala.",
        "Un posizionamento impeccabile. La tua difesa appare molto compatta.",
        "Vedo la tua strategia a lungo termine, {name}. Continua con questo rigore.",
        "Spinta efficace. Sposti il fuoco dell'azione sul mio settore più debole.",
        "Bella mossa, {name}. Stai anticipando con cura le mie intenzioni.",
        "Sviluppo armonioso. Non hai lasciato punti deboli evidenti.",
        "Un'idea brillante, {name}. Metti sotto stress il mio piano di gioco.",
        "Gioco di alta qualità. È un piacere misurarmi con questa precisione.",
    ],
    "TACTICAL_TENSION": [
        "La posizione è complessa, {name}. Equilibrio dinamico affascinante.",
        "Tensione alta al centro. Nessuno dei due concede varchi gratuiti.",
        "Una partita molto serrata, {name}. Ogni singolo tempo può rivelarsi decisivo.",
        "L'iniziativa è contesa con vigore su entrambe le ali della scacchiera.",
        "Geometria intrigante. Stiamo costruendo una bella trama tattica.",
        "Ogni pezzo svolge un ruolo chiave. La sfida si fa stimolante.",
        "Bella battaglia posizionale, {name}. Richiede la massima concentrazione.",
        "Nessun cedimento strutturale finora. Una partita di grande maturità.",
        "La scacchiera è un campo di forze invisibili, {name}.",
        "Sento la pressione delle tue linee. Valuto ogni variante con cura.",
        "Lotta accesa sui tempi di sviluppo. Bella sfida intellettuale.",
        "Un confronto strategico di alto livello, {name}.",
        "La scacchiera respira tensione. Un equilibrio che può spezzarsi a ogni mossa.",
        "Calcoli complessi in corso. Nessuna debolezza evidente da entrambi i lati.",
        "Sfumature posizionali interessanti. Vediamo chi troverà per primo il varco.",
    ],
}


STRATOS_OPENING_LINES = [
    "Scacchiera pronta, {name}. Vediamo quale linea tattica sceglierai per questa partita.",
    "Pezzi schierati, {name}. Tocca a te aprire le danze: stupiscimi.",
    "Tutto pronto, {name}. Dimostrami la tua visione strategica.",
    "Nuova sfida, {name}. Affina il tuo calcolo: io non concederò sconti.",
    "Scacchiera azzerata. Sono curiosa di vedere se cambierai piano d'apertura, {name}.",
    "Nuova partita, {name}. La scacchiera è una tabula rasa pronta per la tua strategia.",
    "Inizializzazione completata, {name}. Controlla il centro e coordina bene i pezzi leggeri.",
    "Modulo tattico calibrato. Attendo la tua prima mossa sulla scacchiera, {name}.",
    "Assetto pronto, {name}. Valuta bene ogni tempo di sviluppo sin dalla prima spinta.",
    "Protocollo d'apertura attivo. La scacchiera è nelle tue mani, {name}.",
    "Tutti i pezzi sono nelle loro caselle d'origine, {name}. Massima attenzione alle diagonali.",
    "Geometria azzerata, {name}. Vediamo chi conquisterà per primo l'iniziativa centrale.",
    "Scacchiera caricata. Mente sgombra e concentrazione al massimo, {name}.",
    "Partita avviata. Il tempo è nostro alleato: ragiona con lucidità, {name}.",
    "Scacchiera pronta. Nessuna fretta, {name}: la profondità di calcolo batte l'impulso.",
    "Configurazione operativa completata. Spazio alla pura logica, {name}.",
    "Pezzi in ordine, {name}. Concentrati sulla struttura dei pedoni fin dalle prime mosse.",
    "Nuova contesa strategica. Silenzio, visione e precisione: a te la mossa, {name}.",
    "Modulo attivo, {name}. Il bianco muove per primo: attendevo questo momento.",
    "Schieramento completato. Dimostrami la solidità del tuo repertorio, {name}.",
    "Posizione di partenza impostata. La scacchiera è pronta: mostra la tua maestria, {name}.",
    "Nuova sessione avviata. Rifletti bene prima di toccare il pezzo, {name}.",
]


_RECENT_OPENING_PHRASES: list[str] = []


def get_stratos_opening_phrase(
    user_name: str = "Romano",
    force_speech: bool = False,
    silence_prob: float = 0.45,
) -> Optional[str]:
    """
    Restituisce una frase d'apertura casuale per S.T.R.A.T.O.S. con anti-ripetizione rigorosa,
    oppure None se scatta la probabilità di silenzio operativo all'avvio/riavvio.
    """
    global _RECENT_OPENING_PHRASES
    if not force_speech and random.random() < silence_prob:
        return None

    candidates = [p for p in STRATOS_OPENING_LINES if p not in _RECENT_OPENING_PHRASES]
    if not candidates:
        _RECENT_OPENING_PHRASES.clear()
        candidates = list(STRATOS_OPENING_LINES)

    chosen = random.choice(candidates)
    _RECENT_OPENING_PHRASES.append(chosen)
    if len(_RECENT_OPENING_PHRASES) > 12:
        _RECENT_OPENING_PHRASES.pop(0)

    name = user_name or "Romano"
    return chosen.format(name=name)


class StratosVoiceCommentaryMixin:
    """Mixin per commenti vocali durante la partita e gestione barge-in/interruzione."""

    def _get_varied_line(self, category: str) -> Optional[str]:
        """Seleziona una frase contestuale variata garantendo zero ripetizioni a distanza ravvicinata."""
        lines = STRATOS_VOICE_LINES.get(category, [])
        if not lines:
            return None

        candidates = [l for l in lines if l not in self._recent_utterances]
        if not candidates:
            self._recent_utterances = [u for u in self._recent_utterances if u not in lines]
            candidates = lines

        chosen = random.choice(candidates)
        self._recent_utterances.append(chosen)
        if len(self._recent_utterances) > 25:
            self._recent_utterances.pop(0)

        return chosen.format(name=self._user_name)

    def _speak_opening_and_enable(self, phrase: str) -> None:
        """Riproduce la frase d'apertura e abilita la scacchiera esattamente al termine della voce."""
        try:
            from edge_voice_manager import OctaviaVoice
            vm = OctaviaVoice.get_instance()
            vm.stop()
        except Exception:
            vm = None

        enabled = False

        def _on_finished(_=None):
            nonlocal enabled
            if enabled:
                return
            enabled = True
            self.board_widget.interactive = True
            if vm and hasattr(vm.worker, "finished_speaking"):
                try:
                    vm.worker.finished_speaking.disconnect(_on_finished)
                except Exception:
                    pass

        if vm and hasattr(vm.worker, "finished_speaking"):
            try:
                vm.worker.finished_speaking.connect(_on_finished)
            except Exception:
                pass
            # Timer di sicurezza (timeout massimo 4.5s)
            QTimer.singleShot(4500, _on_finished)
            OctaviaVoice.speak(phrase)
        else:
            self.board_widget.interactive = True
            OctaviaVoice.speak(phrase)

    def _speak(self, text: str, force: bool = False):
        """Riproduce la frase con OctaviaVoice e attiva l'animazione del nucleo."""
        if not text:
            return
        now = time.time()
        if not force and (now - self._last_speech_time < 5.0):
            return

        self._last_speech_time = now
        self._moves_since_speech = 0
        self.lbl_comment.setText(f"« {text} »")
        OctaviaVoice.speak(text)

    def interrupt(self) -> None:
        """
        Interrompe immediatamente qualsiasi operazione attiva in S.T.R.A.T.O.S.:
        - Blocca all'istante la sintesi vocale e l'audio in corso tramite OctaviaVoice.stop()
        - Arresta il thread di calcolo mosse asincrono (StratosAIWorker)
        - Ripristina lo stato del nucleo ottagonale ad alta fedeltà a LISTENING/Standby
        - Riporta l'assistente in uno stato pulito e silenzioso
        """
        try:
            from edge_voice_manager import OctaviaVoice
            OctaviaVoice.stop()
        except Exception:
            pass

        # 1. Arresto cooperativo del thread di calcolo mosse di Octavia (mai QThread.terminate())
        if hasattr(self, "_worker") and self._worker and self._worker.isRunning():
            try:
                if hasattr(self._worker, "interrupt"):
                    self._worker.interrupt()
                self._worker.requestInterruption()
                try:
                    self._worker.move_ready.disconnect()
                except Exception:
                    pass
                self._worker.quit()
                self._worker.wait(250)
            except Exception:
                pass
            self._worker = None

        # 2. Ripristino del nucleo d'angolo su stato silenzioso/ascolto
        if hasattr(self, "corner_core") and self.corner_core:
            self.corner_core.set_state("LISTENING")

        # 3. Aggiornamento stato scacchiera e label commento
        if hasattr(self, "board_widget") and self.board_widget and self.board_widget.board:
            if not self.board_widget.board.is_game_over():
                if self.board_widget.board.turn == chess.WHITE:
                    self.board_widget.interactive = True
                    self.lbl_status.setText(f"TURNO: {self._user_name.upper()} (BIANCHI)")
                    self.lbl_status.setStyleSheet("color: #00ff88; background: transparent;")
                else:
                    self.lbl_status.setText("OCTAVIA // IN PAUSA (INTERROTTO)")
                    self.lbl_status.setStyleSheet("color: #ffaa00; background: transparent;")

        if hasattr(self, "_postgame_timer") and self._postgame_timer:
            try:
                self._postgame_timer.stop()
            except Exception:
                pass
            self._postgame_timer = None

        if hasattr(self, "lbl_comment") and self.lbl_comment:
            self.lbl_comment.setText("« Interruzione eseguita. In ascolto... »")

    def show_postgame_moment(self, index: int, *, speak: bool = True) -> bool:
        """Visualizza sulla scacchiera e commenta a voce un momento critico post-partita."""
        moments = getattr(self, "_postgame_moments", None) or []
        if not moments or not (0 <= index < len(moments)):
            return False

        self._postgame_idx = index
        moment = moments[index]
        fen = moment.get("fen") or moment.get("fen_before") or ""
        played_raw = moment.get("played_move") or moment.get("move_played")
        best_raw = moment.get("best_move")

        played_mv = (
            played_raw
            if (chess and isinstance(played_raw, chess.Move))
            else (chess.Move.from_uci(str(played_raw)) if (chess and played_raw) else None)
        )
        best_mv = (
            best_raw
            if (chess and isinstance(best_raw, chess.Move))
            else (chess.Move.from_uci(str(best_raw)) if (chess and best_raw) else None)
        )

        if hasattr(self, "board_widget") and self.board_widget and fen:
            self.board_widget.set_analysis_move(fen=fen, played_move=played_mv, best_move=best_mv)

        move_num = moment.get("move_num", "?")
        played_san = moment.get("played_san", str(played_raw or ""))
        best_san = moment.get("best_san", str(best_raw or ""))
        eval_drop = moment.get("eval_drop", moment.get("loss", 0))
        tag = moment.get("tag", "MISTAKE")

        if hasattr(self, "lbl_status") and self.lbl_status:
            self.lbl_status.setText(
                f"POST-PARTITA [{index + 1}/{len(moments)}] · {tag} Mossa {move_num}: {played_san} (-{eval_drop} cp) → {best_san}"
            )
            self.lbl_status.setStyleSheet("color: #00ff88; background: transparent;")

        voice_txt = moment.get("voice_comment") or (
            f"Punto critico {index + 1} su {len(moments)}: alla mossa {move_num} "
            f"hai giocato {played_san} cedendo {eval_drop} centipedoni. "
            f"La mossa migliore era {best_san}. {moment.get('explanation', '')}"
        )
        if speak:
            self._speak(voice_txt, force=True)
        elif hasattr(self, "lbl_comment") and self.lbl_comment:
            self.lbl_comment.setText(f"« {voice_txt} »")
        return True

    def show_next_postgame_moment(self, *, speak: bool = True) -> bool:
        """Passa al momento critico successivo della revisione post-partita."""
        moments = getattr(self, "_postgame_moments", None) or []
        next_idx = getattr(self, "_postgame_idx", -1) + 1
        if next_idx < len(moments):
            return self.show_postgame_moment(next_idx, speak=speak)
        if hasattr(self, "_postgame_timer") and self._postgame_timer:
            self._postgame_timer.stop()
        return False

    def narrate_postgame_blunders(
        self,
        moments: list[dict],
        *,
        speak: bool = True,
        auto_step_ms: int = 0,
    ) -> None:
        """Avvia la narrazione guidata dei momenti critici post-partita evidenziandoli sulla scacchiera."""
        self._postgame_moments = list(moments or [])
        self._postgame_idx = 0
        if not self._postgame_moments:
            msg = f"Partita molto solida, {self._user_name}: non ho rilevato errori critici da correggere."
            if speak:
                self._speak(msg, force=True)
            elif hasattr(self, "lbl_comment") and self.lbl_comment:
                self.lbl_comment.setText(f"« {msg} »")
            return

        self.show_postgame_moment(0, speak=speak)

        if auto_step_ms > 0 and len(self._postgame_moments) > 1:
            if hasattr(self, "_postgame_timer") and self._postgame_timer:
                self._postgame_timer.stop()
            timer = QTimer(self)
            timer.setInterval(auto_step_ms)
            timer.timeout.connect(lambda: self.show_next_postgame_moment(speak=speak))
            timer.start()
            self._postgame_timer = timer

    def narrate_puzzle_prompt(self, puzzle: dict, *, speak: bool = True) -> str:
        """Annuncia la sfida 'Puzzle dai tuoi errori' chiedendo all'utente la mossa di riscatto."""
        move_num = puzzle.get("move_num", "?")
        played_san = puzzle.get("played_san", puzzle.get("played_move", ""))
        eval_drop = puzzle.get("eval_drop", 0)
        prompt = (
            f"Puzzle dai tuoi errori, {self._user_name}: in questa posizione alla mossa {move_num} "
            f"avevi giocato {played_san} perdendo {eval_drop} centipedoni. "
            "Trova sulla scacchiera la mossa migliore per riscattarti!"
        )
        if speak:
            self._speak(prompt, force=True)
        elif hasattr(self, "lbl_comment") and self.lbl_comment:
            self.lbl_comment.setText(f"« {prompt} »")
        return prompt

    def narrate_puzzle_outcome(
        self,
        solved: bool,
        puzzle: dict,
        played_san: str = "",
        *,
        speak: bool = True,
    ) -> str:
        """Comunica l'esito del tentativo nel puzzle (riscatto riuscito o spiegazione tattica)."""
        best_san = puzzle.get("best_san", puzzle.get("best_move", ""))
        explanation = puzzle.get("explanation", "")
        if solved:
            msg = (
                f"Riscatto perfetto, {self._user_name}! {best_san} è esattamente la mossa ottimale. "
                f"{explanation}"
            ).strip()
        else:
            msg = (
                f"Quasi, {self._user_name}: con {played_san or 'questa mossa'} non risolvi del tutto la posizione. "
                f"La linea corretta era {best_san}. {explanation}"
            ).strip()

        if speak:
            self._speak(msg, force=True)
        elif hasattr(self, "lbl_comment") and self.lbl_comment:
            self.lbl_comment.setText(f"« {msg} »")
        return msg
