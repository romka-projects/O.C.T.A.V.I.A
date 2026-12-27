package com.octavia.remote.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.octavia.remote.network.TelemetryData
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaTextDim

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun TelemetryCard(
    telemetry: TelemetryData,
    modifier: Modifier = Modifier
) {
    val uptimeLabel = if (telemetry.uptime.isNotBlank()) "UP ${telemetry.uptime}" else "LIVE"

    OctaviaChamferedPanel(
        modifier = modifier,
        active = true,
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        OctaviaSectionHeader(
            title = "Monitor Sistema",
            badgeText = uptimeLabel,
            badgeColor = OctaviaEmerald
        )

        // Riga 1: Gauge ottagonali CPU & RAM (identici al pannello sinistro del PC)
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            OctaviaOctagonGauge(
                label = "CPU",
                valueText = "${telemetry.cpuPercent.toInt()}%",
                subText = telemetry.cpuTempC?.let { "${it.toInt()}°C" } ?: "LOAD",
                progress = telemetry.cpuPercent / 100f,
                isWarning = telemetry.cpuPercent >= 85f || (telemetry.cpuTempC ?: 0f) >= 82f,
                modifier = Modifier.weight(1f)
            )
            OctaviaOctagonGauge(
                label = "RAM",
                valueText = "${telemetry.ramPercent.toInt()}%",
                subText = "${"%.1f".format(telemetry.ramUsedGb)}/${"%.0f".format(telemetry.ramTotalGb)}G",
                progress = telemetry.ramPercent / 100f,
                isWarning = telemetry.ramPercent >= 85f,
                modifier = Modifier.weight(1f)
            )
        }

        // Riga 2: Gauge ottagonali GPU & Energia
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            val gpuPct = telemetry.gpuPercent
            OctaviaOctagonGauge(
                label = "GPU",
                valueText = gpuPct?.let { "${it.toInt()}%" } ?: "N/D",
                subText = telemetry.gpuTempC?.let { "${it.toInt()}°C" } ?: "IDLE",
                progress = (gpuPct ?: 0f) / 100f,
                isWarning = (gpuPct ?: 0f) >= 85f || (telemetry.gpuTempC ?: 0f) >= 82f,
                modifier = Modifier.weight(1f)
            )

            val bat = telemetry.battery
            OctaviaOctagonGauge(
                label = "Energia",
                valueText = bat?.let { "${it.percent.toInt()}%" } ?: "AC",
                subText = when {
                    bat == null -> "RETE"
                    bat.plugged -> "⚡ AC"
                    else -> "BATT"
                },
                progress = bat?.let { it.percent / 100f } ?: 1f,
                isWarning = bat != null && bat.percent < 20f && !bat.plugged,
                modifier = Modifier.weight(1f)
            )
        }

        // Pillole compatte stato moduli attivi
        FlowRow(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            val musicActive = telemetry.musicState.equals("PLAYING", ignoreCase = true)
            OctaviaHudBadge(
                text = "♪ Musica: ${telemetry.musicState}",
                color = if (musicActive) OctaviaEmerald else OctaviaTextDim
            )
            OctaviaHudBadge(
                text = "◷ Z.O.N.E.: ${telemetry.zoneState.state}",
                color = if (telemetry.zoneState.isActive) OctaviaAmberBright else OctaviaTextDim
            )
            OctaviaHudBadge(
                text = if (telemetry.voiceSpeaking) "◉ Voce: In parlato" else "◉ Voce: Pronto",
                color = if (telemetry.voiceSpeaking) OctaviaCyan else OctaviaTextDim
            )
        }
    }
}
