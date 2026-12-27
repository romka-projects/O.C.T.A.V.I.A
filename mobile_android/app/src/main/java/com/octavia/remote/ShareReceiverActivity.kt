package com.octavia.remote

import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.lifecycleScope
import com.octavia.remote.discovery.DiscoveryState
import com.octavia.remote.ui.components.HudButtonAccent
import com.octavia.remote.ui.components.OctaviaChamferedButton
import com.octavia.remote.ui.components.OctaviaChamferedPanel
import com.octavia.remote.ui.components.OctaviaSectionHeader
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaRemoteTheme
import com.octavia.remote.ui.theme.OctaviaTextDim
import com.octavia.remote.ui.theme.OctaviaTextPrimary
import kotlinx.coroutines.launch

/**
 * Android Share Target (`Intent.ACTION_SEND`, text/plain):
 * permette di selezionare testo o un link da Chrome/YouTube/WhatsApp, toccare
 * "Condividi -> Invia a Octavia" e inviarlo istantaneamente negli appunti o nel browser del PC.
 */
class ShareReceiverActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val sharedText = extractSharedText(intent)
        if (sharedText.isNullOrBlank()) {
            Toast.makeText(this, "Nessun testo o link condiviso.", Toast.LENGTH_SHORT).show()
            finish()
            return
        }

        val extractedUrl = extractFirstHttpUrl(sharedText)

        // Se è testo semplice senza link, copia istantaneamente negli appunti del PC e chiude
        if (extractedUrl == null) {
            dispatchToPc(sharedText, mode = "clipboard")
            return
        }

        // Se contiene un URL (Chrome/YouTube/WhatsApp), offre scelta istantanea Browser / Appunti / Vault
        setContent {
            OctaviaRemoteTheme {
                ShareChoiceSheet(
                    url = extractedUrl,
                    onOpenInBrowser = { dispatchToPc(extractedUrl, mode = "open_url") },
                    onCopyToClipboard = { dispatchToPc(sharedText, mode = "clipboard") },
                    onArchiveToVault = { archiveLinkToVault(extractedUrl, sharedText) },
                    onDismiss = { finish() }
                )
            }
        }
    }

    private fun archiveLinkToVault(url: String, context: String) {
        val app = application as OctaviaApp
        val server = (app.discoveryManager.state.value as? DiscoveryState.Connected)?.server
            ?: app.authRepository.getRemoteServer()
            ?: app.authRepository.getLastServer()

        if (server == null || !app.authRepository.hasDeviceToken()) {
            Toast.makeText(this, "Associa prima Octavia Remote al PC.", Toast.LENGTH_LONG).show()
            finish()
            return
        }

        lifecycleScope.launch {
            val res = app.apiClient.archiveLink(server, url = url, context = context)
            val toastMsg = res.fold(
                onSuccess = { it.message },
                onFailure = { "Archiviazione fallita: ${it.message ?: "PC offline"}" }
            )
            Toast.makeText(applicationContext, toastMsg, Toast.LENGTH_SHORT).show()
            finish()
        }
    }

    private fun dispatchToPc(payload: String, mode: String) {
        val app = application as OctaviaApp
        val server = (app.discoveryManager.state.value as? DiscoveryState.Connected)?.server
            ?: app.authRepository.getRemoteServer()
            ?: app.authRepository.getLastServer()

        if (server == null || !app.authRepository.hasDeviceToken()) {
            Toast.makeText(this, "Associa prima Octavia Remote al PC.", Toast.LENGTH_LONG).show()
            finish()
            return
        }

        lifecycleScope.launch {
            val res = app.apiClient.sendRemoteCommand(server, payload, mode = mode)
            val toastMsg = res.fold(
                onSuccess = { it.message },
                onFailure = { "Invio fallito: ${it.message ?: "PC offline"}" }
            )
            Toast.makeText(applicationContext, toastMsg, Toast.LENGTH_SHORT).show()
            finish()
        }
    }

    private fun extractSharedText(intent: Intent?): String? {
        if (intent?.action != Intent.ACTION_SEND) return null
        return intent.getStringExtra(Intent.EXTRA_TEXT)?.trim()
    }

    private fun extractFirstHttpUrl(text: String): String? {
        val regex = Regex("""https?://\S+""", RegexOption.IGNORE_CASE)
        return regex.find(text)?.value?.trimEnd('.', ',', ')', ']', '"', '\'')
    }
}

@Composable
private fun ShareChoiceSheet(
    url: String,
    onOpenInBrowser: () -> Unit,
    onCopyToClipboard: () -> Unit,
    onArchiveToVault: () -> Unit,
    onDismiss: () -> Unit
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.65f))
            .clickable(onClick = onDismiss),
        contentAlignment = Alignment.BottomCenter
    ) {
        OctaviaChamferedPanel(
            active = true,
            contentPadding = PaddingValues(18.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
            modifier = Modifier
                .fillMaxWidth()
                .padding(16.dp)
                .clickable(enabled = false, onClick = {})
        ) {
            OctaviaSectionHeader(
                title = "Invia a O.C.T.A.V.I.A. PC",
                badgeText = "BRIDGE",
                badgeColor = OctaviaAmberBright
            )
            Text(
                text = url,
                style = MaterialTheme.typography.bodyMedium,
                color = OctaviaTextPrimary,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis
            )
            Text(
                text = "Scegli come gestire questo link sul PC:",
                style = MaterialTheme.typography.labelSmall,
                color = OctaviaTextDim
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                OctaviaChamferedButton(
                    onClick = onOpenInBrowser,
                    accent = HudButtonAccent.AMBER,
                    modifier = Modifier.weight(1f)
                ) {
                    Text("APRI BROWSER", style = MaterialTheme.typography.labelSmall, color = OctaviaTextPrimary)
                }
                OctaviaChamferedButton(
                    onClick = onCopyToClipboard,
                    accent = HudButtonAccent.CYAN,
                    modifier = Modifier.weight(1f)
                ) {
                    Text("APPUNTI PC", style = MaterialTheme.typography.labelSmall, color = OctaviaEmerald)
                }
            }
            OctaviaChamferedButton(
                onClick = onArchiveToVault,
                accent = HudButtonAccent.NEUTRAL,
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("◈ ARCHIVIA NEL VAULT", style = MaterialTheme.typography.labelSmall, color = OctaviaCyan)
            }
        }
    }
}
