"""
HudCanvas: sfera energetica del nucleo cinetico, onde sonore e rendering dello stato visivo.
"""
from __future__ import annotations
import math
import random
import time
from PyQt6.QtCore import (QEasingCurve, QLineF, QObject, QPointF, QPoint, QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer, pyqtSignal)
from PyQt6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QFontDatabase, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QPolygonF)
from PyQt6.QtWidgets import QWidget, QSizePolicy
from ui_components.theme import C, qcol, HAVE_VIDEO
from ui_components.quantum_core import render_quantum_core

class HudCanvas(QWidget):
    def __init__(self, assistant_name: str = "Octavia", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted    = False
        self.speaking = False
        self.state    = "INITIALISING"
        self._assistant_name = assistant_name
        self.bg_style = "transparent"

        self._core_phase = 0.0

        # Stato dell'O.C.T.A.V.I.A. Holographic Quantum Core 3D
        self._q_rot_x = 0.35
        self._q_rot_y = 0.0
        self._q_rot_z = 0.0
        self._shock_octagons: list[dict] = []

        self._tick       = 0
        self._scale      = 1.0
        self._tgt_scale  = 1.0
        self._last_t     = time.time()
        self._step_t     = time.time()
        self._blink      = True
        self._blink_tick = 0

        # Cache della faccia ridimensionata: il ridimensionamento fluido è oneroso, quindi conserviamo
        # l'ultimo risultato e lo ricostruiamo solo quando cambia la dimensione (quantizzata).

        # Livello statico a griglia di punti, pre-renderizzato una volta per dimensione/tema in una pixmap
        # in modo che paintEvent lo disegni in un'unica chiamata invece di migliaia di drawPoint().
        self._grid_cache: QPixmap | None = None
        self._grid_key = None
        # Contatore per limitare la frequenza di ridisegno (i frame inattivi scendono a ~20 Hz — vedi _step()).
        self._paint_tick = 0

        # Reattività audio in tempo reale: _live_amp viene scritto dai thread audio
        # (0.0–1.0), _amp_disp è il valore smussato letto dal codice di rendering.
        self._live_amp  = 0.0
        self._amp_disp  = 0.0
        # (frames, start_time, hop) inviati dal thread di riproduzione — vedi
        # push_visemes(). None significa "nessuna pianificazione; usa il livello semplice".
        self._visemes = None
        self._vis_i = None        # primo frame della pianificazione non ancora passato alla bocca
        self._base_scale = 1.0    # target di "respirazione" lenta; amp viene aggiunto per ogni frame

        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(16)

        # Stato per la sostituzione temporanea con il Pomodoro Ottagonale
        self.pomodoro_active = False
        self.pomodoro_state = "IDLE"
        self.pomodoro_mode = "light"
        self.pomodoro_time_left = 0
        self.pomodoro_total = 1

    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: trasmette una sequenza temporale di frame (livello, apertura, larghezza).

        Il thread di riproduzione scrive fino a 200 ms di audio in una sola operazione, quindi un singolo
        livello medio muoverebbe la bocca solo cinque volte al secondo — abbastanza per
        sfarfallare, ma non abbastanza per articolare. Invia invece l'intera sequenza di frame
        da 20 ms qui e `_step()` li riproduce sincronizzandoli con il clock di sistema, al passo
        con l'audio inviato agli altoparlanti.

        `at` è l'orario reale in cui questo lotto *inizierà a suonare*, tracciato dal chiamante
        come cursore di riproduzione. Non corrisponde all'istante della chiamata, e la differenza
        è fondamentale: `stream.write` ritorna non appena il buffer accetta i campioni, quindi i lotti
        consecutivi vengono consegnati molto più velocemente di quanto vengano riprodotti.
        Ancorare ciascun lotto al momento presente faceva partire ogni blocco mentre il precedente
        stava ancora suonando, sovrascrivendo la pianificazione dopo pochi frame e facendo muovere
        la bocca solo per l'istante iniziale di ogni 200 ms — motivo per cui non corrispondeva alle parole.

        I lotti successivi vengono quindi *accodati* in una sequenza temporale continua, non sostituiti.
        Un paragrafo costituisce un'unica sequenza; la bocca evita così di cadere in un vuoto
        a ogni transizione di blocco per poi dover risalire.
        """
        try:
            if not frames:
                return
            hop = max(1e-3, float(hop))
            at = float(at)
            new = list(frames)
            cur = self._visemes
            if cur is not None:
                old, t0, ohop = cur
                if abs(ohop - hop) < 1e-6:
                    # Dove si colloca questo lotto nella sequenza temporale esistente?
                    i = int(round((at - t0) / hop))
                    if 0 <= i <= len(old) + 1:
                        # Continua (o si sovrappone leggermente a) ciò che è già
                        # in coda: estende invece di ripartire. Rimuove ciò che è
                        # già stato riprodotto in modo che la lista non cresca a dismisura
                        # durante una risposta lunga.
                        merged = old[:i] + new
                        played = int((time.time() - t0) / hop) - 2
                        if played > 60:
                            merged = merged[played:]
                            t0 += played * hop
                            if self._vis_i is not None:
                                self._vis_i = max(0, self._vis_i - played)
                        self._visemes = (merged, t0, hop)
                        return
            self._visemes = (new, at, hop)
            self._vis_i = None
        except Exception:
            pass

    def stop_visemes(self) -> None:
        """Arresta istantaneamente la riproduzione dei visemi e azzera l'ampiezza (Barge-In)."""
        self._visemes = None
        self._vis_i = None
        self._live_amp = 0.0
        self._amp_disp = 0.0
        self.speaking = False
        try:
            self.update()
        except Exception:
            pass

    def set_followup_active(self, active: bool, remaining_s: float = 0.0) -> None:
        """Indica visivamente se la finestra di conversazione continua (Follow-up Window) è attiva."""
        self.followup_active = bool(active)
        self.followup_remaining = max(0.0, float(remaining_s or 0.0))
        if self.followup_active and not self.muted:
            self.state = "FOLLOWUP"
            self.speaking = False
        try:
            self.update()
        except Exception:
            pass

    def set_audio_level(self, level: float) -> None:
        """Punto di ingresso thread-safe per i thread audio. Memorizza il valore maggiore tra
        il livello in arrivo e il valore corrente, così che brevi intervalli tra i blocchi
        non facciano balbettare la forma d'onda; _step() ne gestisce il decadimento graduale."""
        try:
            lv = float(level)
        except (TypeError, ValueError):
            return
        if lv < 0.0:
            lv = 0.0
        elif lv > 1.0:
            lv = 1.0
        if lv > self._live_amp:
            self._live_amp = lv

    def set_state(self, state: str) -> None:
        """Imposta lo stato del nucleo quantistico (LISTENING, SPEAKING, THINKING, MUTED)."""
        self.state = str(state).upper()
        self.speaking = (self.state == "SPEAKING")
        self.muted = (self.state == "MUTED")
        if self._on_screen():
            self.update()

    def set_pomodoro_data(self, active: bool, state: str, mode: str, time_left: int, total: int):
        """Attiva o disattiva la visualizzazione del timer ottagonale al posto del nucleo."""
        self.pomodoro_active = active
        self.pomodoro_state = state
        self.pomodoro_mode = mode
        self.pomodoro_time_left = time_left
        self.pomodoro_total = max(1, total)

        # Forza il ridisegno immediato e pulito del canvas per evitare glitch di trasparenza
        self.update()

    def set_active_display(self, display_mode: str):
        """Imposta la modalità di visualizzazione: 'core' per il nucleo olografico, 'timer' per il Pomodoro."""
        if display_mode in ("timer", "pomodoro"):
            self.pomodoro_active = True
            if self.pomodoro_state == "IDLE":
                self.pomodoro_state = "FOCUS"
                if self.pomodoro_time_left <= 0:
                    self.pomodoro_time_left = 25 * 60
                    self.pomodoro_total = 25 * 60
        else:
            self.pomodoro_active = False
            self.pomodoro_state = "IDLE"
        self.update()

    def _make_grid(self, W: int, H: int) -> QPixmap:
        """Pre-renderizza lo sfondo statico a griglia di punti in una pixmap trasparente,
        così che paintEvent possa disegnarlo una volta per frame invece di eseguire un ciclo
        annidato di drawPoint() sull'intero widget ogni 16 ms."""
        pm = QPixmap(max(1, W), max(1, H))
        pm.fill(Qt.GlobalColor.transparent)
        gp = QPainter(pm)
        gp.setPen(QPen(qcol(C.PRI_GHO), 1))
        for x in range(0, W, 48):
            for y in range(0, H, 48):
                gp.drawPoint(x, y)
        gp.end()
        return pm

    def _step(self):
        win = self.window()
        is_win_visible = bool(win and win.isVisible())
        if not self.isVisible() or not is_win_visible:
            return
        self._tick += 1
        now = time.time()

        # ── Reattività audio in tempo reale ──────────────────────────────────
        # Una pianificazione dei visemi, se in riproduzione, fornisce sia il livello
        # che la forma della bocca per questo esatto istante; altrimenti si ricorre al livello
        # di picco inviato dai thread audio.
        v_open = v_wide = v_level = None
        v_seq = None
        sched = self._visemes
        if sched is not None:
            frames, t0, hop = sched
            i = int((now - t0) / hop)
            if 0 <= i < len(frames):
                # Consegna *ogni* frame trascorso dall'ultimo tick, non solo quello
                # sotto il cursore. Questo timer gira a 60 Hz ma il ridisegno è
                # limitato e la macchina potrebbe essere occupata, quindi un tick può coprire due
                # o tre frame da 20 ms — e la chiusura di una consonante dura solo due
                # frame. Campionarne uno solo scartando gli altri causava la perdita
                # delle pause tra le parole.
                j = self._vis_i if self._vis_i is not None else i
                v_seq = frames[max(0, j):i + 1]
                self._vis_i = max(j, i + 1)
                v_level, v_open, v_wide = frames[i]
                if v_seq:
                    peak = max(f[0] for f in v_seq)
                    if peak > self._live_amp:
                        self._live_amp = peak
            elif i >= len(frames):
                self._visemes = None        # pianificazione completata
                self._vis_i = None

        # I thread audio inviano i picchi in _live_amp; decade verso il silenzio in modo che
        # le pause tra i blocchi sfumino anziché bloccarsi, quindi viene smussato.
        self._live_amp *= 0.86
        self._amp_disp += (self._live_amp - self._amp_disp) * 0.45
        amp = self._amp_disp

        # Fase integrata del nucleo: moltiplicare il clock di sistema per una frequenza che varia
        # con lo stato farebbe sobbalzare gli anelli nell'istante in cui Octavia inizia a parlare.
        dt = now - self._step_t
        self._step_t = now
        self._core_phase += min(0.10, max(0.0, dt))

        # Nucleo reattore cinetico: target base di "respirazione" lenta, incrementato dal livello audio.
        if now - self._last_t > (0.12 if self.speaking else 0.5):
            if self.speaking:
                self._base_scale = 1.03
            elif self.muted:
                self._base_scale = random.uniform(0.998, 1.002)
            else:
                self._base_scale = random.uniform(1.001, 1.008)
            self._last_t = now

        if self.muted:
            self._tgt_scale = self._base_scale
        elif self.speaking:
            self._tgt_scale = self._base_scale + amp * 0.13
        else:
            self._tgt_scale = self._base_scale + amp * 0.06

        sp = 0.38 if self.speaking else (0.30 if amp > 0.02 else 0.15)
        self._scale += (self._tgt_scale - self._scale) * sp

        # ── Cinematica del 3D Octahedron (d8) e Octagonal Voice Core ──────────
        speed = 1.0 + amp * 3.2
        self._q_rot_y += 0.016 * speed
        self._q_rot_x = 0.36 + math.sin(self._core_phase * 0.7) * 0.12
        self._q_rot_z = math.cos(self._core_phase * 0.5) * 0.07

        # Trigger impulsi ottagonali sui picchi della voce
        if amp > 0.58 and random.random() > 0.65:
            self._shock_octagons.append({'scale': 1.0, 'alpha': 255})

        for so in self._shock_octagons[:]:
            so['scale'] += 0.042 + amp * 0.03
            so['alpha'] -= 7
            if so['alpha'] <= 0 or so['scale'] > 2.3:
                self._shock_octagons.remove(so)

        self._blink_tick += 1
        if self._blink_tick >= 38:
            self._blink = not self._blink
            self._blink_tick = 0
            _blinked = True
        else:
            _blinked = False

        # Limitazione della frequenza di ridisegno — avanzare lo stato di animazione qui sopra è leggero a
        # 60 Hz, ma il ridisegno è oneroso. Lo stato attivo (parlato, audio, elaborazione) gira
        # a ~30 Hz, che è il frame rate tradizionalmente impiegato nelle animazioni dei personaggi parlanti
        # ed è indistinguibile in questo contesto; lo stato inattivo scende a ~20 Hz
        # così che un HUD a riposo non saturi un core della CPU. La resa visiva rimane fluida
        # in entrambi i casi perché lo stato dell'animazione continua ad avanzare a 60 Hz.
        self._paint_tick = (self._paint_tick + 1) % 6
        active = (self.speaking or amp > 0.02
                  or self.state in ("THINKING", "PROCESSING"))
        if _blinked or (self._paint_tick % 2 == 0 if active
                        else self._paint_tick % 3 == 0):
            # Non c'è nulla a schermo quando la finestra è nascosta o ridotta a icona, quindi
            # renderizzare l'avatar al suo interno sarebbe un puro spreco — e questa applicazione
            # è pensata per restare attiva tutto il giorno. Lo stato dell'animazione qui sopra continua ad avanzare,
            # riprendendo il movimento a metà senza scatti al ritorno dell'utente.
            if self._on_screen():
                self.update()

    def _on_screen(self) -> bool:
        """Restituisce True solo quando questo canvas è effettivamente visibile all'utente."""
        try:
            if not self.isVisible():
                return False
            win = self.window()
            return not (win.isMinimized() or win.isHidden())
        except Exception:
            return True      # non bloccare mai il rendering dell'HUD per un errore di visibilità

    # ── nucleo del reattore ──────────────────────────────────────────────────
    # Il punto focale per chiunque preferisca non avere un volto visibile.
    # Costruito con le stesse risorse del volto — QPainter software, niente GPU — e
    # secondo lo stesso principio: ogni elemento ha un significato. Gli anelli ruotano
    # alla velocità definita dallo stato, l'anello dello spettro riflette il reale livello audio,
    # e il nucleo si illumina con la voce. Nessun elemento è mera decorazione animata
    # fine a se stessa, che era ciò che rendeva inespressiva la vecchia sfera luminosa.

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():      # dispositivo non pronto (es. dimensione 0 durante il layout) — ignora in sicurezza
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Lo sfondo a 3 modalità (Opaco / Traslucido / Trasparente) e la griglia tecnica
        # sono disegnati a schermo intero da HudBackgroundWidget; HudCanvas resta trasparente
        # per integrarsi senza cuciture con il resto della schermata.
        bg_style = getattr(self, "bg_style", "transparent")

        W, H = self.width(), self.height()
        cx, cy = W / 2, H / 2
        fw = min(W, H)

        # ── O.C.T.A.V.I.A. Holographic Quantum Core 3D o Pomodoro Ottagonale ──
        _sy_status = cy + fw * 0.40
        _band_t = 12.0
        _band_h = max(60.0, _sy_status - 12.0 - _band_t)
        _r = min(W * 0.46, _band_h / 2.0)
        _core_cy = cy if bg_style == "transparent" else (_band_t + _band_h / 2.0)

        # Rendering del Quantum Core con integrazione nativa Pomodoro Ottagonale
        try:
            render_quantum_core(
                p, cx, _core_cy,
                r_base=_r * 0.72,
                t=self._core_phase,
                amp=self._amp_disp,
                c_pri=qcol(C.PRI),
                c_acc=qcol(C.ACC),
                state="MUTED" if self.muted else ("SPEAKING" if self.speaking else self.state),
                show_label=False,
                rot_x=self._q_rot_x,
                rot_y=self._q_rot_y,
                rot_z=self._q_rot_z,
                shock_octagons=self._shock_octagons,
                pomodoro_active=getattr(self, "pomodoro_active", False),
                pomodoro_state=getattr(self, "pomodoro_state", "FOCUS"),
                pomodoro_time_left=getattr(self, "pomodoro_time_left", 0),
                pomodoro_total=getattr(self, "pomodoro_total", 1)
            )
        except Exception:
            pass

        # Solo se NON è trasparente disegna il badge di stato ("IN ASCOLTO" / ecc.)
        sy = _sy_status
        if bg_style != "transparent":
            if self.muted:
                label_txt = "SILENZIATO"
                accent_col = qcol(C.MUTED_C)
                dot_col = qcol(C.MUTED_C)
            elif self.speaking:
                label_txt = "IN PARLATO"
                accent_col = QColor("#FF8C00")
                dot_col = QColor("#FFA500")
            elif self.state == "THINKING":
                label_txt = "ELABORAZIONE"
                accent_col = QColor("#FF8C00")
                dot_col = QColor("#FFB833")
            elif self.state == "PROCESSING":
                label_txt = "IN CORSO"
                accent_col = QColor("#FF8C00")
                dot_col = QColor("#FFB833")
            elif self.state == "LISTENING":
                label_txt = "IN ASCOLTO"
                accent_col = QColor("#FF8C00")
                dot_col = QColor("#FFA500")
            else:
                state_it = {"ONLINE": "ONLINE", "OFFLINE": "OFFLINE", "STANDBY": "IN STANDBY", "SLEEPING": "IN STANDBY"}.get(self.state, self.state)
                label_txt = state_it
                accent_col = QColor("#00E5FF")
                dot_col = QColor("#00E5FF")

            badge_font = QFont("Courier New", 10, QFont.Weight.Bold)
            p.setFont(badge_font)
            fm = p.fontMetrics()
            tw = float(fm.horizontalAdvance(label_txt))
            dot_space = 18.0
            inner_w = tw + dot_space + 26.0
            bh = 26.0
            bx = (W - inner_w) * 0.5
            by = float(sy)
            b_rect = QRectF(bx, by, inner_w, bh)
            b_cy = by + bh * 0.5
            cut = 6.0

            # Sfondo scuro traslucido del badge con sfumatura morbida
            badge_bg = QLinearGradient(b_rect.left(), b_cy, b_rect.right(), b_cy)
            badge_bg.setColorAt(0.0, QColor(6, 13, 21, 135))
            badge_bg.setColorAt(0.2, QColor(8, 16, 26, 205))
            badge_bg.setColorAt(0.8, QColor(8, 16, 26, 205))
            badge_bg.setColorAt(1.0, QColor(6, 13, 21, 135))
            bg_path = QPainterPath()
            bg_path.moveTo(b_rect.left() + cut, b_rect.top())
            bg_path.lineTo(b_rect.right() - cut, b_rect.top())
            bg_path.lineTo(b_rect.right(), b_cy)
            bg_path.lineTo(b_rect.right() - cut, b_rect.bottom())
            bg_path.lineTo(b_rect.left() + cut, b_rect.bottom())
            bg_path.lineTo(b_rect.left(), b_cy)
            bg_path.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(badge_bg))
            p.drawPath(bg_path)

            # Sottile cornice orizzontale ciano tenue sul badge
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(0, 229, 255, 58), 0.9))
            p.drawLine(QPointF(b_rect.left() + cut + 6.0, b_rect.top() + 0.5),
                       QPointF(b_rect.right() - cut - 6.0, b_rect.top() + 0.5))
            p.drawLine(QPointF(b_rect.left() + cut + 6.0, b_rect.bottom() - 0.5),
                       QPointF(b_rect.right() - cut - 6.0, b_rect.bottom() - 0.5))

            # Parentesi / archi laterali smussati in ambra (#FF8C00) con glow morbido
            left_br = QPainterPath(QPointF(b_rect.left() + cut + 5.0, b_rect.top() + 1.0))
            left_br.lineTo(QPointF(b_rect.left() + cut, b_rect.top() + 1.0))
            left_br.lineTo(QPointF(b_rect.left() + 0.5, b_cy))
            left_br.lineTo(QPointF(b_rect.left() + cut, b_rect.bottom() - 1.0))
            left_br.lineTo(QPointF(b_rect.left() + cut + 5.0, b_rect.bottom() - 1.0))

            right_br = QPainterPath(QPointF(b_rect.right() - cut - 5.0, b_rect.top() + 1.0))
            right_br.lineTo(QPointF(b_rect.right() - cut, b_rect.top() + 1.0))
            right_br.lineTo(QPointF(b_rect.right() - 0.5, b_cy))
            right_br.lineTo(QPointF(b_rect.right() - cut, b_rect.bottom() - 1.0))
            right_br.lineTo(QPointF(b_rect.right() - cut - 5.0, b_rect.bottom() - 1.0))

            for gw, ga in ((4.8, 42), (2.6, 95), (1.45, 235)):
                gcol = QColor(accent_col)
                gcol.setAlpha(ga)
                p.setPen(QPen(gcol, gw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.drawPath(left_br)
                p.drawPath(right_br)

            # Mini-linee guida laterali in ciano tenue all'esterno delle parentesi
            p.setPen(QPen(QColor(0, 229, 255, 72), 1.0))
            p.drawLine(QPointF(b_rect.left() - 16.0, b_cy), QPointF(b_rect.left() - 4.0, b_cy))
            p.drawLine(QPointF(b_rect.right() + 4.0, b_cy), QPointF(b_rect.right() + 16.0, b_cy))

            # Pallino luminoso vettoriale in ambra/arancione brillante con pulsazione fluida
            pulse = 0.72 + 0.28 * math.sin(self._tick * 0.14) if not self.muted else 0.55
            dot_x = b_rect.left() + 17.0
            dot_pt = QPointF(dot_x, b_cy)
            halo_r = 7.5 * (0.9 + 0.15 * pulse)
            halo = QRadialGradient(dot_pt, halo_r)
            c_mid = QColor(dot_col); c_mid.setAlpha(int(170 * pulse))
            c_out = QColor(accent_col); c_out.setAlpha(0)
            halo.setColorAt(0.0, QColor(255, 244, 210, int(245 * pulse)))
            halo.setColorAt(0.38, c_mid)
            halo.setColorAt(1.0, c_out)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(halo))
            p.drawEllipse(dot_pt, halo_r, halo_r)

            p.setBrush(QBrush(QColor(255, 240, 200, 240) if not self.muted else dot_col))
            p.drawEllipse(dot_pt, 2.7, 2.7)

            # Testo "IN ASCOLTO" nitido in ambra luminosa / bianco caldo
            txt_col = QColor("#FFE3B3") if self.state == "LISTENING" and not self.muted else dot_col
            p.setPen(QPen(txt_col, 1))
            text_rect = QRectF(dot_x + 9.0, by, tw + 6.0, bh)
            p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label_txt)

        # Barra segmentata / equalizzatore orizzontale in ciano tenue (#00E5FF a bassa opacità)
        wy = sy + 32
        N = 32
        seg_w = 6.0
        seg_gap = 2.5
        total_eq_w = N * seg_w + (N - 1) * seg_gap
        wx0 = (W - total_eq_w) * 0.5
        amp = self._amp_disp
        mid = (N - 1) / 2.0
        base_line_y = wy + 16.0

        # Sottile linea di base in ciano molto tenue sotto l'equalizzatore
        p.setPen(QPen(QColor(0, 229, 255, 42), 1.0))
        p.drawLine(QPointF(wx0 - 6.0, base_line_y + 1.5), QPointF(wx0 + total_eq_w + 6.0, base_line_y + 1.5))

        for i in range(N):
            sx = wx0 + i * (seg_w + seg_gap)
            if self.muted:
                hgt = 2.0
                cl = QColor(255, 51, 102, 110)
            else:
                env = (1.0 - abs(i - mid) / max(1.0, mid)) ** 0.75
                shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.18 + i * 0.65)
                idle = 2.2 + 1.8 * env * (0.6 + 0.4 * math.sin(self._tick * 0.09 + i * 0.55))
                hgt = max(2.0, min(15.0, idle + amp * 15.0 * env * shimmer))
                if amp > 0.06:
                    alpha = int(min(215, 95 + hgt * 8.0))
                    cl = QColor(0, 229, 255, alpha)
                else:
                    alpha = int(52 + 48 * env)
                    cl = QColor(0, 229, 255, alpha)
            p.fillRect(QRectF(sx, base_line_y - hgt, seg_w, hgt), cl)

        p.end()

