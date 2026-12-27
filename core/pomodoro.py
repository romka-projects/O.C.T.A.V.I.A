"""
Core Pomodoro Engine - Gestione dei cicli di studio (Leggero 25/5 e Intenso 45/10).
"""
import time
import threading

STATE_IDLE = "IDLE"
STATE_FOCUS = "FOCUS"
STATE_SHORT_BREAK = "SHORT_BREAK"
STATE_LONG_BREAK = "LONG_BREAK"

MODE_LIGHT = "light"      # 25 min focus / 5 min pausa
MODE_INTENSE = "intense"  # 45 min focus / 10 min pausa


class PomodoroEngine:
    def __init__(self, on_state_change=None, on_tick=None):
        self.state = STATE_IDLE
        self.mode = MODE_LIGHT
        self.cycles_completed = 0
        self.time_left = 0
        self._total_duration = 0
        self._running = False
        self._thread = None
        self._lock = threading.Lock()
        
        self.on_state_change = on_state_change  # callback(state, mode, time_left)
        self.on_tick = on_tick                  # callback(time_left, total_duration)

    def start(self, mode: str = MODE_LIGHT, duration_minutes: int | None = None):
        with self._lock:
            self.mode = mode if mode in (MODE_LIGHT, MODE_INTENSE) else MODE_LIGHT
            self.state = STATE_FOCUS
            if duration_minutes is not None:
                mins = max(1, min(180, int(duration_minutes)))
                self.time_left = mins * 60
            else:
                self.time_left = 25 * 60 if self.mode == MODE_LIGHT else 45 * 60
            self._total_duration = self.time_left
            self._running = True
            curr_state = self.state
            curr_mode = self.mode
            curr_time = self.time_left

        if self.on_state_change:
            self.on_state_change(curr_state, curr_mode, curr_time)

        if not self._thread or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, daemon=True, name="pomodoro-engine")
            self._thread.start()

    def pause(self):
        with self._lock:
            if self.state != STATE_IDLE:
                self._running = not self._running
            return self._running

    def stop(self):
        with self._lock:
            self._running = False
            self.state = STATE_IDLE
            self.time_left = 0
            self._total_duration = 0
            curr_mode = self.mode
        if self.on_state_change:
            self.on_state_change(STATE_IDLE, curr_mode, 0)

    def reset(self):
        """Arresta e azzera completamente il timer e i cicli."""
        with self._lock:
            self._running = False
            self.state = STATE_IDLE
            self.time_left = 0
            self._total_duration = 0
            self.cycles_completed = 0
            curr_mode = self.mode
        if self.on_state_change:
            self.on_state_change(STATE_IDLE, curr_mode, 0)

    def get_state(self) -> dict:
        """Restituisce uno snapshot thread-safe dello stato corrente del timer Z.O.N.E."""
        with self._lock:
            return {
                "state": self.state,
                "mode": self.mode,
                "time_left": self.time_left,
                "total_duration": self._total_duration,
                "running": self._running,
                "cycles_completed": self.cycles_completed,
            }

    def _loop(self):
        while True:
            time.sleep(1.0)
            state_changed = False
            t = 0
            tot = 0
            new_state = STATE_IDLE
            new_mode = self.mode
            new_time = 0

            with self._lock:
                if not self._running or self.state == STATE_IDLE:
                    continue
                if self.time_left > 0:
                    self.time_left -= 1
                    t = self.time_left
                    tot = self._total_duration
                else:
                    # Transizione di stato automatica
                    if self.state == STATE_FOCUS:
                        self.cycles_completed += 1
                        if self.cycles_completed % 4 == 0:
                            self.state = STATE_LONG_BREAK
                            self.time_left = 20 * 60 if self.mode == MODE_LIGHT else 30 * 60
                        else:
                            self.state = STATE_SHORT_BREAK
                            self.time_left = 5 * 60 if self.mode == MODE_LIGHT else 10 * 60
                    else:
                        # Fine della pausa, torna al focus
                        self.state = STATE_FOCUS
                        self.time_left = 25 * 60 if self.mode == MODE_LIGHT else 45 * 60
                    
                    self._total_duration = self.time_left
                    new_state = self.state
                    new_mode = self.mode
                    new_time = self.time_left
                    state_changed = True
                    t = self.time_left
                    tot = self._total_duration

            try:
                if state_changed:
                    if self.on_state_change:
                        self.on_state_change(new_state, new_mode, new_time)
                elif self.on_tick:
                    self.on_tick(t, tot)
            except Exception as e:
                print(f"[PomodoroEngine] Errore notifica callback: {e}")
