package com.octavia.remote.ui.components

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.LinkOff
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.octavia.remote.discovery.DiscoveryState
import com.octavia.remote.network.ConnectionMode
import com.octavia.remote.ui.theme.OctaviaAmber
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaCrimson
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaTextDim
import com.octavia.remote.ui.theme.OctaviaTextPrimary

@Composable
fun ConnectionHeader(
    discoveryState: DiscoveryState,
    connectionMode: ConnectionMode,
    isPaired: Boolean,
    onRefreshDiscovery: () -> Unit,
    onOpenRemoteSettings: () -> Unit,
    onUnpair: () -> Unit,
    modifier: Modifier = Modifier
) {
    val pulse by rememberInfiniteTransition(label = "corePulse").animateFloat(
        initialValue = 0.42f,
        targetValue = 1.0f,
        animationSpec = infiniteRepeatable(
            animation = tween(1050, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "pulseAlpha"
    )

    val isConnected = discoveryState is DiscoveryState.Connected
    val latencyMs = (discoveryState as? DiscoveryState.Connected)?.latencyMs

    val (statusBadge, statusColor, deviceTitle, deviceDetail) = when (discoveryState) {
        is DiscoveryState.Connected -> {
            val routeLabel = if (discoveryState.server.isRemote) "TAILSCALE" else "LAN LOCALE"
            Quadruple(
                "CONNESSO",
                OctaviaEmerald,
                "${discoveryState.server.serviceName} · $routeLabel",
                if (discoveryState.server.isRemote) {
                    discoveryState.server.baseUrl
                } else {
                    "${discoveryState.server.host}:${discoveryState.server.port}"
                }
            )
        }
        is DiscoveryState.Searching -> Quadruple(
            "IN ATTESA",
            OctaviaAmberBright,
            "Ricerca terminale (${connectionMode.label})",
            discoveryState.detail
        )
        is DiscoveryState.Unreachable -> Quadruple(
            "DISCONNESSO",
            OctaviaCrimson,
            "Terminale non raggiungibile",
            discoveryState.message
        )
    }

    OctaviaChamferedPanel(
        modifier = modifier,
        chamfer = 10.dp,
        active = isConnected,
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        // Riga 1: Brand HUD PC (`/// O.C.T.A.V.I.A. \\\`) + pulsanti azione header smussati a 45°
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                modifier = Modifier.weight(1f)
            ) {
                Text(
                    text = "///",
                    style = MaterialTheme.typography.labelSmall,
                    color = OctaviaAmber
                )
                Text(
                    text = "O.C.T.A.V.I.A.",
                    style = MaterialTheme.typography.titleMedium,
                    color = OctaviaCyan,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Text(
                    text = "\\\\\\",
                    style = MaterialTheme.typography.labelSmall,
                    color = OctaviaAmber
                )
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                OctaviaHeaderIconButton(
                    onClick = onOpenRemoteSettings,
                    accent = HudButtonAccent.CYAN
                ) {
                    Icon(
                        imageVector = Icons.Default.Settings,
                        contentDescription = "Impostazioni connessione Tailscale",
                        tint = OctaviaCyan,
                        modifier = Modifier.size(18.dp)
                    )
                }
                OctaviaHeaderIconButton(
                    onClick = onRefreshDiscovery,
                    accent = HudButtonAccent.AMBER
                ) {
                    Icon(
                        imageVector = Icons.Default.Refresh,
                        contentDescription = "Riconnetti",
                        tint = OctaviaAmberBright,
                        modifier = Modifier.size(18.dp)
                    )
                }
                if (isPaired) {
                    OctaviaHeaderIconButton(
                        onClick = onUnpair,
                        accent = HudButtonAccent.DANGER
                    ) {
                        Icon(
                            imageVector = Icons.Default.LinkOff,
                            contentDescription = "Disassocia dispositivo",
                            tint = OctaviaCrimson,
                            modifier = Modifier.size(18.dp)
                        )
                    }
                }
            }
        }

        // Riga 2: Badge dinamico Connesso / In attesa / Disconnesso + Indicatore qualità segnale & latenza
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            val badgeShape = CutCornerShape(5.dp)
            Row(
                modifier = Modifier
                    .clip(badgeShape)
                    .background(statusColor.copy(alpha = 0.14f))
                    .border(1.dp, statusColor.copy(alpha = 0.58f), badgeShape)
                    .padding(horizontal = 10.dp, vertical = 5.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(7.dp)
            ) {
                Box(
                    modifier = Modifier
                        .size(8.dp)
                        .alpha(if (discoveryState is DiscoveryState.Searching || isConnected) pulse else 1f)
                        .clip(CircleShape)
                        .background(statusColor)
                )
                Text(
                    text = statusBadge,
                    style = MaterialTheme.typography.labelSmall,
                    color = statusColor
                )
            }

            OctaviaSignalIndicator(
                latencyMs = latencyMs,
                isConnected = isConnected
            )
        }

        // Riga 3: Identificativo dispositivo & dettagli rete
        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            Text(
                text = "◈ $deviceTitle",
                style = MaterialTheme.typography.labelMedium,
                color = OctaviaTextPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
            Text(
                text = "$deviceDetail  ·  ${connectionMode.label.uppercase()}",
                style = MaterialTheme.typography.labelSmall,
                color = OctaviaTextDim,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }

        // Accento inferiore centrale ambra come HudHeaderBar del PC
        Box(
            modifier = Modifier.fillMaxWidth(),
            contentAlignment = Alignment.Center
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth(0.32f)
                    .height(2.dp)
                    .background(OctaviaAmber.copy(alpha = 0.85f))
            )
        }
    }
}

private data class Quadruple<A, B, C, D>(
    val first: A,
    val second: B,
    val third: C,
    val fourth: D
)
