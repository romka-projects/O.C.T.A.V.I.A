package com.octavia.remote.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import com.octavia.remote.network.ConnectionMode
import com.octavia.remote.network.HealthCheckResult
import com.octavia.remote.ui.theme.OctaviaAmber
import com.octavia.remote.ui.theme.OctaviaAmberBg
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaBorder
import com.octavia.remote.ui.theme.OctaviaCrimson
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaSurface
import com.octavia.remote.ui.theme.OctaviaTextDim
import com.octavia.remote.ui.theme.OctaviaTextPrimary

/**
 * Dialog Impostazioni Connessione Ibrida (LAN NSD + Tailscale VPN) nello stile HUD PC O.C.T.A.V.I.A.
 */
@Composable
fun RemoteSettingsDialog(
    currentTailscaleUrl: String,
    currentMode: ConnectionMode,
    isTesting: Boolean,
    lastTestResult: HealthCheckResult?,
    onTestAndReconnect: (tailscaleUrl: String, mode: ConnectionMode) -> Unit,
    onDismiss: () -> Unit,
    isPilotEnabled: Boolean = false,
    isPilotServiceActive: Boolean = false,
    onTogglePilotMode: () -> Unit = {},
    onOpenAccessibilitySettings: () -> Unit = {}
) {
    var urlInput by rememberSaveable(currentTailscaleUrl) { mutableStateOf(currentTailscaleUrl) }
    var selectedMode by rememberSaveable(currentMode) { mutableStateOf(currentMode) }
    var validationError by rememberSaveable { mutableStateOf<String?>(null) }

    Dialog(onDismissRequest = onDismiss) {
        OctaviaChamferedPanel(
            active = true,
            contentPadding = PaddingValues(18.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            OctaviaSectionHeader(
                title = "Connessione Ibrida",
                badgeText = selectedMode.label,
                badgeColor = OctaviaAmberBright
            )

            Text(
                text = "In modalità Auto l'app prova la LAN locale (3s) e passa automaticamente a Tailscale su 4G/5G o Wi-Fi esterni.",
                style = MaterialTheme.typography.bodySmall,
                color = OctaviaTextDim
            )

            Text(
                text = "MODALITÀ CONNESSIONE",
                style = MaterialTheme.typography.labelSmall,
                color = OctaviaCyan
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                ConnectionMode.entries.forEach { mode ->
                    val selected = (mode == selectedMode)
                    FilterChip(
                        selected = selected,
                        onClick = { selectedMode = mode },
                        shape = CutCornerShape(6.dp),
                        label = {
                            Text(
                                text = mode.label,
                                style = MaterialTheme.typography.labelSmall
                            )
                        },
                        modifier = Modifier.weight(1f),
                        colors = FilterChipDefaults.filterChipColors(
                            containerColor = OctaviaSurface,
                            labelColor = OctaviaTextDim,
                            selectedContainerColor = OctaviaAmberBg,
                            selectedLabelColor = OctaviaAmberBright
                        ),
                        border = FilterChipDefaults.filterChipBorder(
                            enabled = true,
                            selected = selected,
                            borderColor = OctaviaBorder,
                            selectedBorderColor = OctaviaAmber
                        )
                    )
                }
            }

            OutlinedTextField(
                value = urlInput,
                onValueChange = {
                    urlInput = it
                    validationError = null
                },
                shape = CutCornerShape(7.dp),
                label = { Text("IP / URL Tailscale del PC") },
                placeholder = { Text("https://100.x.y.z:8000", color = OctaviaTextDim) },
                supportingText = {
                    Text(
                        "Es. https://100.84.12.5:8000 oppure https://desktop-octavia.tailxxxx.ts.net:8000",
                        style = MaterialTheme.typography.labelSmall,
                        color = OctaviaTextDim
                    )
                },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                colors = OutlinedTextFieldDefaults.colors(
                    focusedContainerColor = OctaviaSurface,
                    unfocusedContainerColor = OctaviaSurface,
                    focusedBorderColor = OctaviaAmber,
                    unfocusedBorderColor = OctaviaBorder,
                    focusedTextColor = OctaviaTextPrimary,
                    unfocusedTextColor = OctaviaTextPrimary,
                    focusedLabelColor = OctaviaAmberBright,
                    unfocusedLabelColor = OctaviaTextDim,
                    cursorColor = OctaviaCyan
                )
            )

            if (!validationError.isNullOrBlank()) {
                Text(
                    text = "✕ ${validationError!!}",
                    style = MaterialTheme.typography.labelSmall,
                    color = OctaviaCrimson
                )
            }

            if (lastTestResult != null) {
                val badgeColor = when {
                    !lastTestResult.reachable -> OctaviaCrimson
                    lastTestResult.isRemote -> OctaviaAmberBright
                    else -> OctaviaEmerald
                }
                val feedbackText = if (lastTestResult.reachable) {
                    "✓ Connesso (${lastTestResult.detail}) • ${lastTestResult.latencyMs} ms"
                } else {
                    "✕ Non raggiungibile (${lastTestResult.latencyMs} ms) — ${lastTestResult.detail}"
                }
                val resShape = CutCornerShape(6.dp)
                Text(
                    text = feedbackText,
                    style = MaterialTheme.typography.labelSmall,
                    color = badgeColor,
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(resShape)
                        .background(badgeColor.copy(alpha = 0.12f))
                        .border(1.dp, badgeColor.copy(alpha = 0.55f), resShape)
                        .padding(horizontal = 10.dp, vertical = 8.dp)
                )
            }

            OctaviaChamferedButton(
                onClick = {
                    val trimmed = urlInput.trim()
                    if (selectedMode == ConnectionMode.REMOTE_ONLY && trimmed.isEmpty()) {
                        validationError = "Inserisci un URL Tailscale per usare la modalità Solo Remoto."
                        return@OctaviaChamferedButton
                    }
                    if (trimmed.isNotEmpty() && !trimmed.contains(".") && !trimmed.contains("localhost")) {
                        validationError = "Indirizzo non valido (es. https://100.84.12.5:8000)."
                        return@OctaviaChamferedButton
                    }
                    onTestAndReconnect(trimmed, selectedMode)
                },
                accent = HudButtonAccent.AMBER,
                isLoading = isTesting,
                minHeight = 48.dp,
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(
                    text = "TESTA E RICONNETTI",
                    style = MaterialTheme.typography.labelMedium,
                    color = OctaviaTextPrimary
                )
            }

            val pilotBadgeText = when {
                isPilotEnabled && isPilotServiceActive -> "ATTIVO"
                isPilotEnabled && !isPilotServiceActive -> "ACCESSIBILITÀ OFF"
                else -> "DISATTIVO"
            }
            val pilotBadgeColor = when {
                isPilotEnabled && isPilotServiceActive -> OctaviaEmerald
                isPilotEnabled && !isPilotServiceActive -> OctaviaAmberBright
                else -> OctaviaTextDim
            }

            OctaviaSectionHeader(
                title = "Pilot Mode (Accessibilità)",
                badgeText = pilotBadgeText,
                badgeColor = pilotBadgeColor
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                OctaviaChamferedButton(
                    onClick = onTogglePilotMode,
                    accent = if (isPilotEnabled) HudButtonAccent.CYAN else HudButtonAccent.NEUTRAL,
                    minHeight = 40.dp,
                    modifier = Modifier.weight(1f)
                ) {
                    Text(
                        text = if (isPilotEnabled) "DISATTIVA PILOT" else "ATTIVA PILOT",
                        style = MaterialTheme.typography.labelSmall,
                        color = if (isPilotEnabled) OctaviaCyan else OctaviaTextDim
                    )
                }
                OctaviaChamferedButton(
                    onClick = onOpenAccessibilitySettings,
                    accent = HudButtonAccent.AMBER,
                    minHeight = 40.dp,
                    modifier = Modifier.weight(1f)
                ) {
                    Text(
                        text = "ACCESSIBILITÀ",
                        style = MaterialTheme.typography.labelSmall,
                        color = OctaviaAmberBright
                    )
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                if (urlInput.isNotBlank()) {
                    TextButton(
                        enabled = !isTesting,
                        onClick = {
                            urlInput = ""
                            onTestAndReconnect("", ConnectionMode.AUTO)
                        }
                    ) {
                        Text("Cancella URL", color = OctaviaCrimson, style = MaterialTheme.typography.labelSmall)
                    }
                }
                TextButton(onClick = onDismiss) {
                    Text("Chiudi", color = OctaviaTextDim, style = MaterialTheme.typography.labelSmall)
                }
            }
        }
    }
}
