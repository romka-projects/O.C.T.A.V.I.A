package com.octavia.remote.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.ContentPaste
import androidx.compose.material.icons.filled.OpenInBrowser
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.octavia.remote.ui.theme.OctaviaAmber
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaBorder
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaSurface
import com.octavia.remote.ui.theme.OctaviaTextDim
import com.octavia.remote.ui.theme.OctaviaTextPrimary

@Composable
fun QuickCommandBar(
    onSendCommand: (String) -> Unit,
    onCopyToPcClipboard: (String) -> Unit,
    onOpenUrlOnPc: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    var input by rememberSaveable { mutableStateOf("") }
    val hasInput = input.trim().isNotEmpty()

    OctaviaChamferedPanel(
        modifier = modifier,
        active = hasInput,
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        OctaviaSectionHeader(
            title = "Bridge PC & Comandi",
            badgeText = "E2E SYNC",
            badgeColor = OctaviaAmberBright
        )

        OutlinedTextField(
            value = input,
            onValueChange = { input = it },
            placeholder = {
                Text(
                    "Comando a O.C.T.A.V.I.A., testo per appunti PC o link https://...",
                    color = OctaviaTextDim
                )
            },
            singleLine = false,
            maxLines = 3,
            shape = CutCornerShape(7.dp),
            modifier = Modifier.fillMaxWidth(),
            colors = OutlinedTextFieldDefaults.colors(
                focusedContainerColor = OctaviaSurface,
                unfocusedContainerColor = OctaviaSurface,
                focusedBorderColor = OctaviaAmber,
                unfocusedBorderColor = OctaviaBorder,
                focusedTextColor = OctaviaTextPrimary,
                unfocusedTextColor = OctaviaTextPrimary,
                cursorColor = OctaviaCyan
            )
        )

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            OctaviaChamferedButton(
                onClick = {
                    val txt = input.trim()
                    if (txt.isNotEmpty()) {
                        onSendCommand(txt)
                        input = ""
                    }
                },
                accent = HudButtonAccent.AMBER,
                enabled = hasInput,
                modifier = Modifier.weight(1.2f)
            ) {
                Icon(
                    imageVector = Icons.AutoMirrored.Filled.Send,
                    contentDescription = null,
                    tint = OctaviaAmberBright,
                    modifier = Modifier.size(16.dp)
                )
                Spacer(modifier = Modifier.width(5.dp))
                Text("INVIA", style = MaterialTheme.typography.labelSmall, color = OctaviaTextPrimary)
            }

            OctaviaChamferedButton(
                onClick = {
                    val txt = input.trim()
                    if (txt.isNotEmpty()) {
                        onCopyToPcClipboard(txt)
                        input = ""
                    }
                },
                accent = HudButtonAccent.CYAN,
                enabled = hasInput,
                modifier = Modifier.weight(1f)
            ) {
                Icon(
                    imageVector = Icons.Default.ContentPaste,
                    contentDescription = null,
                    tint = OctaviaEmerald,
                    modifier = Modifier.size(16.dp)
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text("COPIA", style = MaterialTheme.typography.labelSmall, color = OctaviaEmerald)
            }

            OctaviaChamferedButton(
                onClick = {
                    val txt = input.trim()
                    if (txt.isNotEmpty()) {
                        onOpenUrlOnPc(txt)
                        input = ""
                    }
                },
                accent = HudButtonAccent.NEUTRAL,
                enabled = hasInput,
                modifier = Modifier.weight(1f)
            ) {
                Icon(
                    imageVector = Icons.Default.OpenInBrowser,
                    contentDescription = null,
                    tint = OctaviaCyan,
                    modifier = Modifier.size(16.dp)
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text("APRI", style = MaterialTheme.typography.labelSmall, color = OctaviaCyan)
            }
        }
    }
}
