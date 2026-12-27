package com.octavia.remote.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.octavia.remote.network.MediaState
import com.octavia.remote.ui.theme.OctaviaAmber
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaBorder
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaSurface
import com.octavia.remote.ui.theme.OctaviaTextDim
import com.octavia.remote.ui.theme.OctaviaTextPrimary

@Composable
fun MediaControllerCard(
    media: MediaState,
    onPrev: () -> Unit,
    onPlayPause: () -> Unit,
    onNext: () -> Unit,
    onVolumeChange: (Int) -> Unit,
    modifier: Modifier = Modifier
) {
    var sliderVol by remember { mutableFloatStateOf(media.volume.toFloat()) }
    LaunchedEffect(media.volume) {
        sliderVol = media.volume.toFloat()
    }

    val stateColor = when {
        media.isPlaying -> OctaviaEmerald
        media.state.equals("PAUSED", ignoreCase = true) -> OctaviaAmberBright
        else -> OctaviaTextDim
    }

    OctaviaChamferedPanel(
        modifier = modifier,
        active = media.isPlaying,
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        OctaviaSectionHeader(
            title = "Controllo Media",
            badgeText = media.state.uppercase(),
            badgeColor = stateColor
        )

        // Scheda traccia con bordo sinistro ambra (identica alla versione PC/Web)
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            modifier = Modifier
                .fillMaxWidth()
                .background(OctaviaSurface)
                .border(1.dp, OctaviaCyan.copy(alpha = 0.18f))
                .padding(end = 12.dp, top = 10.dp, bottom = 10.dp)
        ) {
            Box(
                modifier = Modifier
                    .size(width = 3.dp, height = 38.dp)
                    .background(if (media.isPlaying) OctaviaEmerald else OctaviaAmber)
            )
            Box(
                modifier = Modifier
                    .size(36.dp)
                    .clip(CutCornerShape(6.dp))
                    .background(Color(0xFF0A1622))
                    .border(1.dp, OctaviaBorder, CutCornerShape(6.dp)),
                contentAlignment = Alignment.Center
            ) {
                Icon(
                    imageVector = Icons.Default.MusicNote,
                    contentDescription = null,
                    tint = if (media.isPlaying) OctaviaEmerald else OctaviaAmberBright,
                    modifier = Modifier.size(20.dp)
                )
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = media.title.ifBlank { "Nessun brano in riproduzione" },
                    style = MaterialTheme.typography.bodyMedium,
                    color = OctaviaTextPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Text(
                    text = media.artist.ifBlank { "Octavia Music Engine" },
                    style = MaterialTheme.typography.labelSmall,
                    color = OctaviaTextDim,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
        }

        // Pulsanti trasporto smussati a 45° ottimizzati per il pollice (>= 50dp)
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            OctaviaChamferedButton(
                onClick = onPrev,
                accent = HudButtonAccent.NEUTRAL,
                minHeight = 50.dp,
                modifier = Modifier.weight(1f)
            ) {
                Icon(
                    imageVector = Icons.Default.SkipPrevious,
                    contentDescription = "Precedente",
                    tint = OctaviaTextPrimary,
                    modifier = Modifier.size(26.dp)
                )
            }

            OctaviaChamferedButton(
                onClick = onPlayPause,
                accent = HudButtonAccent.AMBER,
                isActive = media.isPlaying,
                minHeight = 52.dp,
                modifier = Modifier.weight(1.35f)
            ) {
                Icon(
                    imageVector = if (media.isPlaying) Icons.Default.Pause else Icons.Default.PlayArrow,
                    contentDescription = "Play o Pausa",
                    tint = if (media.isPlaying) OctaviaEmerald else OctaviaAmberBright,
                    modifier = Modifier.size(28.dp)
                )
            }

            OctaviaChamferedButton(
                onClick = onNext,
                accent = HudButtonAccent.NEUTRAL,
                minHeight = 50.dp,
                modifier = Modifier.weight(1f)
            ) {
                Icon(
                    imageVector = Icons.Default.SkipNext,
                    contentDescription = "Successivo",
                    tint = OctaviaTextPrimary,
                    modifier = Modifier.size(26.dp)
                )
            }
        }

        // Slider volume dual-accent (Ambra attivo + Ciano traccia)
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(CutCornerShape(6.dp))
                .background(OctaviaSurface)
                .border(1.dp, OctaviaCyan.copy(alpha = 0.18f), CutCornerShape(6.dp))
                .padding(horizontal = 12.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Icon(
                        imageVector = Icons.Default.VolumeUp,
                        contentDescription = "Volume",
                        tint = OctaviaCyan,
                        modifier = Modifier.size(16.dp)
                    )
                    Text(
                        text = "VOLUME MASTER",
                        style = MaterialTheme.typography.labelSmall,
                        color = OctaviaTextDim
                    )
                }
                Text(
                    text = "${sliderVol.toInt()}%",
                    style = MaterialTheme.typography.labelMedium,
                    color = OctaviaAmberBright
                )
            }

            Slider(
                value = sliderVol,
                onValueChange = { sliderVol = it },
                onValueChangeFinished = { onVolumeChange(sliderVol.toInt()) },
                valueRange = 0f..100f,
                modifier = Modifier.fillMaxWidth(),
                colors = SliderDefaults.colors(
                    thumbColor = OctaviaAmberBright,
                    activeTrackColor = OctaviaAmber,
                    inactiveTrackColor = OctaviaCyan.copy(alpha = 0.18f)
                )
            )
        }
    }
}
