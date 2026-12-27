"""
Octavia - 3D Octahedron (d8) & Octagonal Voice Core
O.C.T.A.V.I.A. // D8-CORE [OCTA-ACTIVE]

Struttura geometrica pura 3D vettoriale con estetica rigida (zero cerchi):
- Reticolo e onde d'urto rigorosamente ottagonali ad espansione sui picchi vocali
- Telaio ottagonale di contenimento fisso con tacche cardinali e suddivisioni normali
- Struttura vocale ottagonale reattiva (spettro di frequenze a 48 barrette sui lati dell'ottagono)
- Nucleo centrale d8 (Ottaedro regolare 3D a 6 vertici e 8 facce triangolari con Painter's Algorithm e culling)
- d8 interno energetico controrotante in wireframe
- Singolarità fotonica centrale
- Telemetria tattica
"""
from __future__ import annotations
import math
import random
import sys
import time

_fx_cache: dict = {}
_fx_cache_t: float = 0.0

def _get_cached_fx_cfg() -> dict:
    global _fx_cache, _fx_cache_t
    now = time.monotonic()
    if now - _fx_cache_t > 0.5:
        _fx_cache_t = now
        try:
            from memory.config_manager import get_visual_settings, get_zone_style
            _fx_cache = get_visual_settings()
            _fx_cache["zone_timer_style"] = get_zone_style()
        except Exception:
            try:
                from memory.config_manager import _read_full_config, DEFAULT_VISUAL_SETTINGS
                _fx_cache = _read_full_config().get("visual_fx", DEFAULT_VISUAL_SETTINGS)
            except Exception:
                _fx_cache = {
                    "fx_crt_scanlines": True,
                    "fx_floating_particles": True,
                    "fx_circular_waveform": True,
                }
    return _fx_cache
from PyQt6.QtCore import Qt, QTimer, QRectF, QPointF
from PyQt6.QtGui import (
    QPainter, QColor, QPen, QBrush, QPolygonF,
    QRadialGradient, QFont, QPixmap
)
from PyQt6.QtWidgets import QApplication, QWidget, QPushButton, QHBoxLayout, QVBoxLayout, QMenu

_SCANLINES_CACHE: dict[int, QPixmap] = {}


def _get_scanlines_pixmap(box_sz: int) -> QPixmap:
    """Restituisce una QPixmap pre-renderizzata con le scanlines CRT per evitare ~100 drawLine/frame."""
    pm = _SCANLINES_CACHE.get(box_sz)
    if pm is not None:
        return pm
    if len(_SCANLINES_CACHE) >= 6:
        _SCANLINES_CACHE.clear()
    side = max(2, box_sz * 2)
    pm = QPixmap(side, side)
    pm.fill(Qt.GlobalColor.transparent)
    sp = QPainter(pm)
    sp.setPen(QPen(QColor(0, 0, 0, 70), 1))
    for y in range(0, side, 4):
        sp.drawLine(0, y, side, y)
    sp.end()
    _SCANLINES_CACHE[box_sz] = pm
    return pm


def project_3d(x: float, y: float, z: float, rx: float, ry: float, rz: float,
               cx: float, cy: float, fov: float = 380.0):
    """Proiezione geometrica 3D -> 2D con prospettiva e profondità Z (sin/cos calcolati una sola volta)."""
    crx, srx = math.cos(rx), math.sin(rx)
    cry, sry = math.cos(ry), math.sin(ry)
    crz, srz = math.cos(rz), math.sin(rz)
    # Rotazione Y
    x1 = x * cry + z * sry
    z1 = -x * sry + z * cry
    # Rotazione X
    y2 = y * crx - z1 * srx
    z2 = y * srx + z1 * crx
    # Rotazione Z
    x3 = x1 * crz - y2 * srz
    y3 = x1 * srz + y2 * crz

    scale = fov / max(1.0, fov + z2)
    px = cx + x3 * scale
    py = cy + y3 * scale
    return px, py, scale, z2


def render_quantum_core(
    p: QPainter,
    cx: float,
    cy: float,
    r_base: float = 145.0,
    t: float = 0.0,
    amp: float = 0.0,
    c_pri: QColor | None = None,
    c_acc: QColor | None = None,
    state: str = "LISTENING",
    show_label: bool = True,
    rot_x: float | None = None,
    rot_y: float | None = None,
    rot_z: float | None = None,
    shock_octagons: list[dict] | None = None,
    nodes: list[dict] | None = None,
    pomodoro_active: bool = False,
    pomodoro_state: str = "FOCUS",
    pomodoro_time_left: int | float = 0,
    pomodoro_total: int | float = 1,
):
    """
    Rendering modulare e scalabile per l'O.C.T.A.V.I.A. 3D Octahedron (d8) & Octagonal Voice Core,
    con integrazione nativa della cornice ottagonale del Pomodoro durante le sessioni di studio.
    """
    # ── Integrazione nativa Timer Z.O.N.E. (stessa grafica degli ottagoni prestazioni) ──
    if pomodoro_active and pomodoro_state != "IDLE":
        from ui_components.octagon_gauge import render_octagon_timer

        total_sec = float(pomodoro_total) if pomodoro_total > 0 else 1.0
        progress = max(0.0, min(1.0, pomodoro_time_left / total_sec))
        mins, secs = divmod(int(max(0, pomodoro_time_left)), 60)
        time_str = f"{mins:02d}:{secs:02d}"

        st_upper = str(pomodoro_state).upper()
        if st_upper == "FOCUS":
            phase_txt = "FOCUS"
        elif "LONG" in st_upper:
            phase_txt = "PAUSA LUNGA"
        elif "BREAK" in st_upper or "SHORT" in st_upper:
            phase_txt = "PAUSA"
        else:
            phase_txt = st_upper

        render_octagon_timer(
            p,
            cx,
            cy,
            r_base * 1.92,
            time_text=time_str,
            progress=progress,
            header_left="Z.O.N.E.",
            header_right=phase_txt,
            unit_text="MIN:SEC",
            bottom_text=f"{progress * 100.0:.0f}%",
            badge_label="Z.O.N.E.",
        )
        return

    sf = max(0.10, r_base / 145.0)
    fov = 380.0 * sf

    speed = 1.0 + amp * 3.2
    if rot_y is None:
        rot_y = t * 0.016 * speed * 45.0
    if rot_x is None:
        rot_x = 0.36 + math.sin(t * 0.7) * 0.12
    if rot_z is None:
        rot_z = math.cos(t * 0.5) * 0.07

    # Palette cromatica in base allo stato
    if state == "MUTED":
        pri = QColor("#ff3366")
        acc = QColor("#80112a")
        white = QColor("#ff6688")
    elif state == "SPEAKING":
        pri = c_pri or QColor("#00e5ff")
        acc = c_acc or QColor("#ff7700")
        white = QColor("#ffffff")
    elif state in ("THINKING", "PROCESSING"):
        pri = c_pri or QColor("#00d4ff")
        acc = QColor("#ffcc00")
        white = QColor("#ffea75")
    else:  # ASCOLTO / STANDBY
        pri = c_pri or QColor("#00d4ff")
        acc = c_acc or QColor("#00ff88")
        white = QColor("#ffffff")

    cfg = _get_cached_fx_cfg()
    fx_scanlines = cfg.get("fx_crt_scanlines", True)
    fx_particles = cfg.get("fx_floating_particles", True)
    fx_circular = cfg.get("fx_circular_waveform", True)

    # ── 1. RETICOLO E ONDE D'URTO OTTAGONALI SUI PICCHI (ZERO CERCHI) ──
    p.setBrush(Qt.BrushStyle.NoBrush)
    if shock_octagons:
        for so in shock_octagons:
            s_r = 92.0 * sf * so['scale']
            pts_so = []
            for i in range(8):
                ang = i * (2.0 * math.pi / 8.0)
                px, py, _, _ = project_3d(s_r * math.cos(ang), 0.0, s_r * math.sin(ang),
                                          rot_x, rot_y, rot_z, cx, cy, fov)
                pts_so.append(QPointF(px, py))
            p.setPen(QPen(QColor(white.red(), white.green(), white.blue(), int(so['alpha'])), max(0.8, 1.2 * sf)))
            p.drawPolygon(QPolygonF(pts_so))
    elif amp > 0.58 and sf >= 0.25:
        # Shockwave procedurale se non passata da lista esterna
        shk_scale = 1.0 + (amp - 0.58) * 1.8
        shk_alpha = int(min(220, (amp - 0.58) * 550))
        s_r = 92.0 * sf * shk_scale
        pts_so = []
        for i in range(8):
            ang = i * (2.0 * math.pi / 8.0)
            px, py, _, _ = project_3d(s_r * math.cos(ang), 0.0, s_r * math.sin(ang),
                                      rot_x, rot_y, rot_z, cx, cy, fov)
            pts_so.append(QPointF(px, py))
        p.setPen(QPen(QColor(white.red(), white.green(), white.blue(), shk_alpha), max(0.8, 1.2 * sf)))
        p.drawPolygon(QPolygonF(pts_so))

    # ── 2. TELAIO MILLIMETRICO OTTAGONALE 3D SINCRONIZZATO CON L'ASSE DEL d8 ──
    if sf >= 0.22:
        r_frame = 130.0 * sf
        # 8 Vertici 3D nel piano equatoriale dell'ottaedro
        v_frame_3d = []
        for i in range(8):
            ang = i * (2.0 * math.pi / 8.0)
            v_frame_3d.append((r_frame * math.cos(ang), 0.0, r_frame * math.sin(ang)))

        # Proiezione 3D dei vertici con la STESSA matrice di rotazione del d8
        proj_frame = []
        for vx, vy, vz in v_frame_3d:
            px, py, sc, z_val = project_3d(vx, vy, vz, rot_x, rot_y, rot_z, cx, cy, fov)
            proj_frame.append((QPointF(px, py), sc, z_val))

        # Disegno degli 8 segmenti dell'ottagono e delle tacche millimetriche
        for i in range(8):
            nxt = (i + 1) % 8
            p1, sc1, z1 = proj_frame[i]
            p2, sc2, z2 = proj_frame[nxt]
            v1_3d = v_frame_3d[i]
            v2_3d = v_frame_3d[nxt]

            avg_z = (z1 + z2) / 2.0
            z_norm = max(0.0, min(1.0, (avg_z + 90.0 * sf) / (180.0 * sf)))

            # Segmento perimetrale ottagonale 3D
            alpha_edge = int(max(40, min(255, 75 + z_norm * 85 + amp * 50)))
            p.setPen(QPen(QColor(pri.red(), pri.green(), pri.blue(), alpha_edge), max(0.8, 1.2 * sf)))
            p.drawLine(p1, p2)

            # Tacche di precisione millimetriche lungo il lato (in 3D, normali al segmento)
            dx = v2_3d[0] - v1_3d[0]
            dz = v2_3d[2] - v1_3d[2]
            dist = math.hypot(dx, dz)
            if dist > 0:
                nx = -dz / dist
                nz = dx / dist

                # 4 micro-suddivisioni su ciascuno degli 8 lati
                for sub in range(1, 5):
                    frac = sub / 5.0
                    is_major = (sub == 2 or sub == 3)
                    tlen = (5.5 * sf) if is_major else (3.2 * sf)

                    # Punti base e apice della tacca nello spazio 3D equatoriale
                    bx = v1_3d[0] + dx * frac
                    bz = v1_3d[2] + dz * frac
                    tx = bx + nx * tlen
                    tz = bz + nz * tlen

                    p_bx, p_by, _, zb = project_3d(bx, 0.0, bz, rot_x, rot_y, rot_z, cx, cy, fov)
                    p_tx, p_ty, sc_t, zt = project_3d(tx, 0.0, tz, rot_x, rot_y, rot_z, cx, cy, fov)

                    a_tk = int(max(30, min(255, 95 + z_norm * 90 + (35 if is_major else 0))))
                    c_tk = white if (is_major and z_norm > 0.45) else pri
                    p.setPen(QPen(QColor(c_tk.red(), c_tk.green(), c_tk.blue(), a_tk), max(0.6, 1.0 * sf)))
                    p.drawLine(QPointF(p_bx, p_by), QPointF(p_tx, p_ty))

            # Vertice cardine evidenziato a croce 3D sul vertice i
            rx_t = v1_3d[0] * 1.05
            rz_t = v1_3d[2] * 1.05
            p_rx, p_ry, _, _ = project_3d(rx_t, 0.0, rz_t, rot_x, rot_y, rot_z, cx, cy, fov)
            p.setPen(QPen(white, max(0.8, 1.3 * sf)))
            p.drawLine(p1, QPointF(p_rx, p_ry))

    # ── 3. STRUTTURA VOCALE OTTAGONALE REATTIVA 3D (QUANDO PARLA) ─────
    r_octa_voice = (86.0 + amp * 22.0) * sf
    bars_per_side = 6 if sf >= 0.35 else 3
    p.setBrush(Qt.BrushStyle.NoBrush)

    for side in range(8):
        ang1 = side * (2.0 * math.pi / 8.0)
        ang2 = (side + 1) * (2.0 * math.pi / 8.0)

        # Coordinate 3D dei vertici del settore vocale nel piano equatoriale sincronizzato
        v_s1 = (r_octa_voice * math.cos(ang1), 0.0, r_octa_voice * math.sin(ang1))
        v_s2 = (r_octa_voice * math.cos(ang2), 0.0, r_octa_voice * math.sin(ang2))

        p_s1_x, p_s1_y, _, z_s1 = project_3d(v_s1[0], 0.0, v_s1[2], rot_x, rot_y, rot_z, cx, cy, fov)
        p_s2_x, p_s2_y, _, z_s2 = project_3d(v_s2[0], 0.0, v_s2[2], rot_x, rot_y, rot_z, cx, cy, fov)

        # Bordo perimetrale del settore ottagonale
        z_v_avg = (z_s1 + z_s2) / 2.0
        z_v_norm = max(0.0, min(1.0, (z_v_avg + 80.0 * sf) / (160.0 * sf)))
        p.setPen(QPen(QColor(pri.red(), pri.green(), pri.blue(), int(90 + z_v_norm * 60 + amp * 105)), max(0.8, 1.2 * sf)))
        p.drawLine(QPointF(p_s1_x, p_s1_y), QPointF(p_s2_x, p_s2_y))

        # Raggiera di frequenze che erompe dai lati dell'ottagono in 3D
        dx_v = v_s2[0] - v_s1[0]
        dz_v = v_s2[2] - v_s1[2]
        dist_v = math.hypot(dx_v, dz_v)
        if dist_v > 0:
            nx_v = -dz_v / dist_v
            nz_v = dx_v / dist_v

            for b in range(bars_per_side):
                frac = (b + 0.5) / float(bars_per_side)
                h = math.sin(t * 5.0 + side * 1.2 + b * 0.8)
                bar_len = ((2.0 + max(0.0, h) * 26.0 * amp) * sf) if state != "MUTED" else (1.0 * sf)

                # Base e apice della barretta nello spazio 3D equatoriale sincronizzato
                bx_3d = v_s1[0] + dx_v * frac
                bz_3d = v_s1[2] + dz_v * frac
                tx_3d = bx_3d + nx_v * bar_len
                tz_3d = bz_3d + nz_v * bar_len

                p_bx, p_by, _, zb = project_3d(bx_3d, 0.0, bz_3d, rot_x, rot_y, rot_z, cx, cy, fov)
                p_tx, p_ty, sc_t, zt = project_3d(tx_3d, 0.0, tz_3d, rot_x, rot_y, rot_z, cx, cy, fov)

                b_col = white if bar_len > (15.0 * sf) else (acc if bar_len > (7.0 * sf) else pri)
                p.setPen(QPen(b_col, max(0.7, 1.4 * sf)))
                p.drawLine(QPointF(p_bx, p_by), QPointF(p_tx, p_ty))

    # ── 4. IL NUCLEO CENTRALE d8 (OTTAEDRO REGOLARE 3D) ───────────────
    d8_radius = 56.0 * sf * (1.0 + amp * 0.16)

    # I 6 vertici esatti dell'ottaedro regolare (d8)
    v_d8 = [
        (0.0, -d8_radius, 0.0),
        (0.0, d8_radius, 0.0),
        (d8_radius, 0.0, 0.0),
        (0.0, 0.0, d8_radius),
        (-d8_radius, 0.0, 0.0),
        (0.0, 0.0, -d8_radius)
    ]

    proj_d8 = []
    for vx, vy, vz in v_d8:
        px, py, sc, z_val = project_3d(vx, vy, vz, rot_x, rot_y, rot_z, cx, cy, fov)
        proj_d8.append((QPointF(px, py), z_val))

    # Le 8 facce triangolari del d8
    d8_faces = [
        (0, 2, 3), (0, 3, 4), (0, 4, 5), (0, 5, 2),  # Piramide superiore (4 triangoli)
        (1, 3, 2), (1, 4, 3), (1, 5, 4), (1, 2, 5)   # Piramide inferiore (4 triangoli)
    ]

    def get_d8_face_depth(f):
        return (proj_d8[f[0]][1] + proj_d8[f[1]][1] + proj_d8[f[2]][1]) / 3.0

    sorted_d8 = sorted(d8_faces, key=get_d8_face_depth, reverse=False)

    for v0, v1, v2 in sorted_d8:
        pt0, z0 = proj_d8[v0]
        pt1, z1 = proj_d8[v1]
        pt2, z2 = proj_d8[v2]

        cross = (pt1.x() - pt0.x()) * (pt2.y() - pt0.y()) - (pt1.y() - pt0.y()) * (pt2.x() - pt0.x())
        is_front = cross < 0.0

        avg_z = (z0 + z1 + z2) / 3.0
        z_norm = max(0.0, min(1.0, (avg_z + 80.0 * sf) / (160.0 * sf)))

        if is_front:
            fill_a = int(35 + z_norm * 55 + amp * 95)
            fill_c = QColor(pri.red(), pri.green(), pri.blue(), min(180, fill_a))
            edge_c = QColor(white.red(), white.green(), white.blue(), int(180 + z_norm * 75))
            pen_w = max(1.0, 1.7 * sf)
        else:
            fill_c = QColor(0, 15, 26, 30)
            edge_c = QColor(pri.red(), pri.green(), pri.blue(), int(100 + z_norm * 70))
            pen_w = max(0.8, 1.2 * sf)

        p.setBrush(QBrush(fill_c))
        p.setPen(QPen(edge_c, pen_w))
        p.drawPolygon(QPolygonF([pt0, pt1, pt2]))

    # ── 5. d8 INTERNO CONTROROTANTE (CUORE ENERGETICO) ────────────────
    r_inner_d8 = d8_radius * 0.45
    v_inner = [
        (0.0, -r_inner_d8, 0.0), (0.0, r_inner_d8, 0.0),
        (r_inner_d8, 0.0, 0.0), (0.0, 0.0, r_inner_d8),
        (-r_inner_d8, 0.0, 0.0), (0.0, 0.0, -r_inner_d8)
    ]
    proj_inner = []
    for vx, vy, vz in v_inner:
        px, py, sc, z_val = project_3d(vx, vy, vz, -rot_x * 0.8, -rot_y * 1.6, -rot_z, cx, cy, fov)
        proj_inner.append(QPointF(px, py))

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(acc.red(), acc.green(), acc.blue(), int(160 + amp * 90)), max(0.8, 1.3 * sf)))
    for v0, v1, v2 in d8_faces:
        p.drawPolygon(QPolygonF([proj_inner[v0], proj_inner[v1], proj_inner[v2]]))

    # ── 6. SINGOLARITÀ CENTRALE FOTONICA (PUNTO LUCE) ─────────────────
    r_sing = (8.0 + amp * 14.0) * sf
    g_sing = QRadialGradient(cx, cy, r_sing)
    g_sing.setColorAt(0.0, QColor(255, 255, 255, 255))
    g_sing.setColorAt(0.35, QColor(acc.red(), acc.green(), acc.blue(), 230))
    g_sing.setColorAt(0.80, QColor(pri.red(), pri.green(), pri.blue(), 110))
    g_sing.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.setBrush(QBrush(g_sing))
    p.setPen(QPen(QColor(white.red(), white.green(), white.blue(), 180), max(0.8, 1.0 * sf)))
    pts_sing = [
        QPointF(cx + r_sing * math.cos(i * math.pi / 4.0 - math.pi / 8.0),
                cy + r_sing * math.sin(i * math.pi / 4.0 - math.pi / 8.0))
        for i in range(8)
    ]
    p.drawPolygon(QPolygonF(pts_sing))

    # 2. Particelle di Dati Fluttuanti (attive in THINKING o LISTENING se abilitate)
    if fx_particles and state in ("THINKING", "PROCESSING", "LISTENING"):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(acc))
        for i in range(6):
            pt_ang = t * 2.0 + i * (2 * math.pi / 6.0)
            pt_r = r_base * 0.85 + math.sin(t * 3.0 + i) * 12.0
            px = cx + pt_r * math.cos(pt_ang)
            py = cy + (pt_r * 0.5) * math.sin(pt_ang * 1.5)
            p.drawRect(QRectF(px - 2, py - 2, 4, 4))

    # 3. Scanlines CRT orizzontali (se attive — cached QPixmap, 1 drawPixmap per frame)
    if fx_scanlines:
        box_sz = max(4, int(r_base * 1.4))
        p.drawPixmap(int(cx - box_sz), int(cy - box_sz), _get_scanlines_pixmap(box_sz))

    # 4. Spettro Audio Circolare Radiale (se attivo al posto o attorno alla barra)
    if fx_circular and amp > 0.01:
        bars_per_side = 4
        r_ring = r_base * 1.15
        octa_ring_pts = [
            QPointF(cx + r_ring * math.cos(i * math.pi / 4.0 - math.pi / 8.0),
                    cy + r_ring * math.sin(i * math.pi / 4.0 - math.pi / 8.0))
            for i in range(8)
        ]
        p.setPen(QPen(QColor(pri.red(), pri.green(), pri.blue(), 90), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygonF(octa_ring_pts))

        for side in range(8):
            p1 = octa_ring_pts[side]
            p2 = octa_ring_pts[(side + 1) % 8]
            dx = p2.x() - p1.x()
            dy = p2.y() - p1.y()
            seg_len = math.hypot(dx, dy)
            if seg_len > 0:
                nx = -dy / seg_len
                ny = dx / seg_len
            else:
                nx, ny = 0, -1

            for b in range(bars_per_side):
                idx = side * bars_per_side + b
                frac = (b + 0.5) / float(bars_per_side)
                bx = p1.x() + dx * frac
                by = p1.y() + dy * frac
                bar_h = (6.0 + amp * 34.0) * (0.5 + 0.5 * math.sin(t * 4.0 + idx))
                p.setPen(QPen(pri if idx % 2 == 0 else acc, max(1.0, 1.5 * sf)))
                p.drawLine(QPointF(bx, by), QPointF(bx + nx * bar_h, by + ny * bar_h))

    # ── 7. TELEMETRIA TATTICA ─────────────────────────────────────────
    if show_label and sf >= 0.55:
        p.setFont(QFont("Courier New", max(6, int(7 * sf)), QFont.Weight.Bold))
        p.setPen(QPen(QColor(pri.red(), pri.green(), pri.blue(), 160), 1))
        p.drawText(QRectF(cx - 110 * sf, cy + (145.0 * sf), 220 * sf, 16 * sf),
                   Qt.AlignmentFlag.AlignCenter, "O.C.T.A.V.I.A. // D8-CORE [OCTA-ACTIVE]")


class OctaviaD8CoreWidget(QWidget):
    """
    O.C.T.A.V.I.A. — 3D Octahedron (d8) & Octagonal Voice Core Widget.
    Widget 3D ad alta fedeltà con ottaedro d8 a 8 facce, d8 interno controrotante,
    onde d'urto ottagonali e telaio a 8 settori reattivo alla voce.
    """
    def __init__(self, parent=None, show_controls: bool = False):
        super().__init__(parent)
        self.setWindowTitle("O.C.T.A.V.I.A. — 3D Octahedron (d8) & Octagonal Voice Core")
        # Trasparenza hardware al 100% rispetto al desktop di Windows
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.SubWindow
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setStyleSheet("background: transparent;")
        self.resize(650, 720)
        self._drag_pos = None

        self.t = 0.0
        self.amp_disp = 0.0
        self.target_amp = 0.0
        self.state = "SPEAKING"  # LISTENING, SPEAKING, THINKING, MUTED
        self._simulate_audio = True

        # Dinamica di orientamento 3D
        self.rot_y = 0.0
        self.rot_x = 0.38
        self.rot_z = 0.0

        # Onde d'urto rigorosamente ottagonali (zero cerchi)
        self.shock_octagons = []

        self.tmr = QTimer(self)
        self.tmr.timeout.connect(self._step)
        self.tmr.start(16)

        if show_controls:
            self._build_controls()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton and getattr(self, '_drag_pos', None) is not None:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.close()
            event.accept()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #00121b; color: #00d4ff;
                border: 1px solid #00d4ff; font-family: 'Courier New', monospace; font-size: 11px;
            }
            QMenu::item:selected { background-color: #002b40; color: #ffffff; }
        """)
        for s, label in [("LISTENING", "Stato: IN ASCOLTO"), ("SPEAKING", "Stato: IN PARLATO"),
                         ("THINKING", "Stato: ELABORAZIONE"), ("MUTED", "Stato: SILENZIATO")]:
            act = menu.addAction(label)
            act.triggered.connect(lambda _, st=s: self.set_state(st))
        menu.addSeparator()
        close_act = menu.addAction("✕  Chiudi Finestra")
        close_act.triggered.connect(self.close)
        menu.exec(event.globalPos())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def _build_controls(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)

        bar = QHBoxLayout()
        for s, label in [("LISTENING", "IN ASCOLTO"), ("SPEAKING", "IN PARLATO"),
                         ("THINKING", "ELABORAZIONE"), ("MUTED", "SILENZIATO")]:
            b = QPushButton(label)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("""
                QPushButton {
                    background: #00121b; color: #00d4ff;
                    border: 1px solid #0d3347; border-radius: 3px;
                    font-family: 'Courier New', monospace; font-size: 11px;
                    padding: 6px 14px; font-weight: bold;
                }
                QPushButton:hover { background: #002233; border-color: #00d4ff; color: #ffffff; }
            """)
            b.clicked.connect(lambda _, st=s: self.set_state(st))
            bar.addWidget(b)
        root.addLayout(bar)
        root.addStretch()

    def set_state(self, st: str):
        self.state = st

    def set_audio_level(self, level: float):
        """Riceve il livello audio reale in streaming da Octavia."""
        self._simulate_audio = False
        self.target_amp = max(0.0, min(1.0, float(level)))

    def _step(self):
        self.t += 0.022

        # Simulazione audio vocale organica (o pilotata da audio esterno)
        if self._simulate_audio:
            if self.state == "SPEAKING":
                pulse = math.sin(self.t * 3.6) * math.cos(self.t * 1.8)
                self.target_amp = max(0.04, abs(pulse) * 0.94 + random.uniform(0.02, 0.12))
            elif self.state == "LISTENING":
                self.target_amp = 0.05 + (random.uniform(0.0, 0.15) if random.random() > 0.72 else 0.0)
            elif self.state == "THINKING":
                self.target_amp = 0.14 + math.sin(self.t * 8.0) * 0.08
            else:
                self.target_amp = 0.0
        else:
            self.target_amp *= 0.88

        # Filtro reattività vocale
        self.amp_disp += (self.target_amp - self.amp_disp) * 0.34
        amp = self.amp_disp

        # Rotazione 3D dinamica dell'ottaedro (d8) accelerata dalla voce
        speed = 1.0 + amp * 3.2
        self.rot_y += 0.016 * speed
        self.rot_x = 0.36 + math.sin(self.t * 0.7) * 0.12
        self.rot_z = math.cos(self.t * 0.5) * 0.07

        # Impulsi ottagonali che si espandono sui picchi della voce
        if amp > 0.58 and random.random() > 0.65:
            self.shock_octagons.append({'scale': 1.0, 'alpha': 255})

        for so in self.shock_octagons[:]:
            so['scale'] += 0.042 + amp * 0.03
            so['alpha'] -= 7
            if so['alpha'] <= 0 or so['scale'] > 2.3:
                self.shock_octagons.remove(so)

        self.update()

    def _get_colors(self):
        if self.state == "MUTED":
            return QColor("#ff3366"), QColor("#80112a"), QColor("#ff6688")
        if self.state == "SPEAKING":
            return QColor("#00e5ff"), QColor("#ff7700"), QColor("#ffffff")
        if self.state == "THINKING":
            return QColor("#00d4ff"), QColor("#ffcc00"), QColor("#ffea75")
        # ASCOLTO / STANDBY
        return QColor("#00d4ff"), QColor("#00ff88"), QColor("#ffffff")

    def _project_3d(self, x: float, y: float, z: float, rx: float, ry: float, rz: float,
                    cx: float, cy: float, fov: float = 380.0):
        return project_3d(x, y, z, rx, ry, rz, cx, cy, fov)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        W = float(self.width())
        H = float(self.height())
        cx = W / 2.0
        cy = H / 2.0

        pri, acc, white = self._get_colors()
        amp = self.amp_disp

        render_quantum_core(
            p=p,
            cx=cx,
            cy=cy,
            r_base=min(W, H) * 0.22,
            t=self.t,
            amp=amp,
            c_pri=pri,
            c_acc=acc,
            state=self.state,
            show_label=True,
            rot_x=self.rot_x,
            rot_y=self.rot_y,
            rot_z=self.rot_z,
            shock_octagons=self.shock_octagons
        )

        p.end()


# Alias di retrocompatibilità
OctaviaCoreWidget = OctaviaD8CoreWidget
Octavia3DCoreWidget = OctaviaD8CoreWidget


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = OctaviaD8CoreWidget()
    w.show()
    sys.exit(app.exec())
