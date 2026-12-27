package com.octavia.remote.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ContentPaste
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.octavia.remote.discovery.DiscoveryState
import com.octavia.remote.ui.theme.OctaviaAmber
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaBorder
import com.octavia.remote.ui.theme.OctaviaCrimson
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaSurface
import com.octavia.remote.ui.theme.OctaviaTextDim
import com.octavia.remote.ui.theme.OctaviaTextPrimary
import kotlinx.coroutines.delay

@Composable
fun PairingScreen(
    discoveryState: DiscoveryState,
    isPairing: Boolean,
    error: String?,
    onPair: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    var pin by rememberSaveable { mutableStateOf("") }
    val serverReady = discoveryState is DiscoveryState.Connected

    val focusRequester = remember { FocusRequester() }
    val keyboardController = LocalSoftwareKeyboardController.current
    val clipboardManager = LocalClipboardManager.current

    LaunchedEffect(Unit) {
        delay(150L)
        runCatching { focusRequester.requestFocus() }
        keyboardController?.show()
    }

    val submitPin = {
        val cleaned = pin.trim()
        if (cleaned.isNotEmpty() && !isPairing) {
            keyboardController?.hide()
            onPair(cleaned)
        }
    }

    OctaviaChamferedPanel(
        modifier = modifier,
        active = serverReady,
        contentPadding = PaddingValues(20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        // Emblema Core ottagonale dual-accent (Ciano + Ambra)
        Box(
            modifier = Modifier.size(64.dp),
            contentAlignment = Alignment.Center
        ) {
            Canvas(modifier = Modifier.fillMaxSize()) {
                val w = size.width
                val h = size.height
                fun oct(pad: Float): Path {
                    val l = pad; val t = pad; val r = w - pad; val b = h - pad
                    val cut = (r - l) * 0.28f
                    return Path().apply {
                        moveTo(l + cut, t); lineTo(r - cut, t); lineTo(r, t + cut)
                        lineTo(r, b - cut); lineTo(r - cut, b); lineTo(l + cut, b)
                        lineTo(l, b - cut); lineTo(l, t + cut); close()
                    }
                }
                val outer = oct(3.dp.toPx())
                drawPath(outer, color = Color(0xEE050F19))
                drawPath(
                    outer,
                    color = OctaviaCyan.copy(alpha = 0.8f),
                    style = Stroke(width = 1.6.dp.toPx(), join = StrokeJoin.Miter)
                )
                val inner = oct(13.dp.toPx())
                drawPath(
                    inner,
                    brush = Brush.radialGradient(
                        colors = listOf(OctaviaAmberBright, OctaviaAmber.copy(alpha = 0.45f), Color(0xFF06121D)),
                        center = Offset(w * 0.44f, h * 0.42f)
                    )
                )
                drawPath(
                    inner,
                    color = OctaviaAmber,
                    style = Stroke(width = 1.4.dp.toPx(), join = StrokeJoin.Miter)
                )
                drawCircle(color = OctaviaCyan, radius = 4.dp.toPx())
            }
        }

        OctaviaSectionHeader(
            title = "Pairing Terminale",
            badgeText = if (serverReady) "HOST PRONTO" else "RICERCA",
            badgeColor = if (serverReady) OctaviaEmerald else OctaviaAmberBright
        )

        Text(
            text = if (serverReady) {
                "O.C.T.A.V.I.A. PC rilevato. Inserisci il PIN mostrato nella finestra 'Controllo Remoto' del PC: il token verrà salvato in memoria cifrata."
            } else {
                "Puoi già digitare o incollare il PIN di O.C.T.A.V.I.A. PC mentre completiamo il rilevamento LAN / Tailscale (tocca ⚙ in alto per l'URL Tailscale)."
            },
            style = MaterialTheme.typography.bodyMedium,
            color = OctaviaTextDim,
            textAlign = TextAlign.Center
        )

        OutlinedTextField(
            value = pin,
            onValueChange = { raw ->
                pin = raw.filter { it.isLetterOrDigit() }.uppercase().take(16)
            },
            label = { Text("PIN DI ACCESSO") },
            placeholder = { Text("Es. 482915", color = OctaviaTextDim) },
            singleLine = true,
            enabled = !isPairing,
            readOnly = false,
            shape = CutCornerShape(7.dp),
            keyboardOptions = KeyboardOptions(
                keyboardType = KeyboardType.NumberPassword,
                imeAction = ImeAction.Done
            ),
            keyboardActions = KeyboardActions(
                onDone = { submitPin() }
            ),
            trailingIcon = {
                IconButton(
                    enabled = !isPairing,
                    onClick = {
                        val pasted = clipboardManager.getText()?.text.orEmpty()
                        val cleaned = pasted.filter { it.isLetterOrDigit() }.uppercase().take(16)
                        if (cleaned.isNotEmpty()) {
                            pin = cleaned
                        }
                    }
                ) {
                    Icon(
                        imageVector = Icons.Default.ContentPaste,
                        contentDescription = "Incolla PIN",
                        tint = OctaviaAmberBright
                    )
                }
            },
            modifier = Modifier
                .fillMaxWidth()
                .focusRequester(focusRequester),
            colors = OutlinedTextFieldDefaults.colors(
                focusedContainerColor = OctaviaSurface,
                unfocusedContainerColor = OctaviaSurface,
                focusedBorderColor = OctaviaAmber,
                unfocusedBorderColor = OctaviaBorder,
                focusedTextColor = OctaviaAmberBright,
                unfocusedTextColor = OctaviaTextPrimary,
                focusedLabelColor = OctaviaAmberBright,
                unfocusedLabelColor = OctaviaTextDim,
                cursorColor = OctaviaCyan
            )
        )

        if (!error.isNullOrBlank()) {
            Text(
                text = "✕ $error",
                style = MaterialTheme.typography.labelSmall,
                color = OctaviaCrimson,
                textAlign = TextAlign.Center
            )
        }

        Spacer(modifier = Modifier.height(2.dp))

        OctaviaChamferedButton(
            onClick = { submitPin() },
            accent = HudButtonAccent.AMBER,
            enabled = pin.isNotBlank(),
            isLoading = isPairing,
            minHeight = 50.dp,
            modifier = Modifier.fillMaxWidth()
        ) {
            Text(
                text = "CONNETTI E SALVA TOKEN",
                style = MaterialTheme.typography.labelMedium,
                color = OctaviaTextPrimary
            )
        }
    }
}
