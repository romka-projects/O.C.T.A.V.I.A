package com.octavia.remote.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.octavia.remote.network.ZoneState
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaCrimson
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaTextDim
import com.octavia.remote.ui.theme.OctaviaTextPrimary

@Composable
fun ProtocolsZoneCard(
    zone: ZoneState,
    onStartZone: (mode: String, durationMinutes: Int) -> Unit,
    onPauseZone: () -> Unit,
    onResetZone: () -> Unit,
    onRunProtocol: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val zoneColor = when {
        zone.running -> OctaviaAmberBright
        zone.state != "IDLE" -> OctaviaEmerald
        else -> OctaviaTextDim
    }

    OctaviaChamferedPanel(
        modifier = modifier,
        active = zone.isActive,
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        OctaviaSectionHeader(
            title = "Timer Z.O.N.E. & Protocolli",
            badgeText = zone.state,
            badgeColor = zoneColor
        )

        // Orologio digitale centrale ad alta leggibilità (coerente con timer_widget.py PC)
        Text(
            text = if (zone.state == "IDLE" && zone.timeLeftSeconds == 0) "25:00" else zone.formattedRemaining,
            fontFamily = FontFamily.Monospace,
            fontWeight = FontWeight.Bold,
            fontSize = 36.sp,
            letterSpacing = 4.sp,
            color = if (zone.running) OctaviaAmberBright else OctaviaTextPrimary,
            textAlign = TextAlign.Center,
            modifier = Modifier
                .fillMaxWidth()
                .padding(vertical = 2.dp)
        )

        // Controlli rapidi Pomodoro Z.O.N.E. (smussati a 45°, touch >= 48dp)
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            OctaviaChamferedButton(
                onClick = { onStartZone("light", 25) },
                accent = HudButtonAccent.AMBER,
                modifier = Modifier.weight(1f)
            ) {
                Text("25m", style = MaterialTheme.typography.labelMedium, color = OctaviaTextPrimary)
            }
            OctaviaChamferedButton(
                onClick = { onStartZone("intense", 50) },
                accent = HudButtonAccent.CYAN,
                modifier = Modifier.weight(1f)
            ) {
                Text("50m", style = MaterialTheme.typography.labelMedium, color = OctaviaCyan)
            }
            OctaviaChamferedButton(
                onClick = onPauseZone,
                accent = HudButtonAccent.NEUTRAL,
                modifier = Modifier.weight(1f)
            ) {
                Text(
                    text = if (zone.running) "PAUSA" else "RIPR.",
                    style = MaterialTheme.typography.labelSmall,
                    color = OctaviaAmberBright
                )
            }
            OctaviaChamferedButton(
                onClick = onResetZone,
                accent = HudButtonAccent.DANGER,
                modifier = Modifier.weight(1f)
            ) {
                Text("STOP", style = MaterialTheme.typography.labelSmall, color = Color(0xFFFFD5DC))
            }
        }

        // Macro Protocolli 1-Tap
        Text(
            text = "◈ MACRO PROTOCOLLI RAPIDI",
            style = MaterialTheme.typography.labelSmall,
            color = OctaviaTextDim
        )

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            ProtocolButton(
                label = "STUDIO",
                accent = HudButtonAccent.CYAN,
                labelColor = OctaviaEmerald,
                onClick = { onRunProtocol("Attiva Protocollo Studio") },
                modifier = Modifier.weight(1f)
            )
            ProtocolButton(
                label = "DEV",
                accent = HudButtonAccent.AMBER,
                labelColor = OctaviaAmberBright,
                onClick = { onRunProtocol("Attiva Protocollo Dev") },
                modifier = Modifier.weight(1f)
            )
            ProtocolButton(
                label = "STANDBY",
                accent = HudButtonAccent.DANGER,
                labelColor = OctaviaCrimson,
                onClick = { onRunProtocol("Attiva Protocollo Standby") },
                modifier = Modifier.weight(1f)
            )
        }
    }
}

@Composable
private fun ProtocolButton(
    label: String,
    accent: HudButtonAccent,
    labelColor: Color,
    onClick: () -> Unit,
    modifier: Modifier = Modifier
) {
    OctaviaChamferedButton(
        onClick = onClick,
        accent = accent,
        minHeight = 46.dp,
        modifier = modifier
    ) {
        Text(text = label, style = MaterialTheme.typography.labelMedium, color = labelColor)
    }
}
