package com.octavia.remote

import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.octavia.remote.network.ConnectionMode
import com.octavia.remote.ui.OctaviaUiState
import com.octavia.remote.ui.OctaviaViewModel
import com.octavia.remote.ui.components.ApprovalBannerCard
import com.octavia.remote.ui.components.ConnectionHeader
import com.octavia.remote.ui.components.MediaControllerCard
import com.octavia.remote.ui.components.PairingScreen
import com.octavia.remote.ui.components.ProtocolsZoneCard
import com.octavia.remote.ui.components.QuickCommandBar
import com.octavia.remote.ui.components.RemoteSettingsDialog
import com.octavia.remote.ui.components.StackedChannelsSection
import com.octavia.remote.ui.components.TelemetryCard
import com.octavia.remote.ui.theme.OctaviaAmber
import com.octavia.remote.ui.theme.OctaviaAmberBorder
import com.octavia.remote.ui.theme.OctaviaCard
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaObsidian
import com.octavia.remote.ui.theme.OctaviaRemoteTheme
import com.octavia.remote.ui.theme.OctaviaTextPrimary

class MainActivity : ComponentActivity() {

    private val viewModel: OctaviaViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            OctaviaRemoteTheme {
                val uiState by viewModel.uiState.collectAsStateWithLifecycle()
                OctaviaRemoteHudScreen(
                    state = uiState,
                    onRefreshDiscovery = viewModel::refreshDiscovery,
                    onTestAndReconnect = viewModel::testAndReconnect,
                    onClearHealthResult = viewModel::clearLastHealthCheck,
                    onPair = viewModel::pairWithPin,
                    onUnpair = viewModel::unpair,
                    onPrevMedia = { viewModel.controlMedia("prev") },
                    onPlayPauseMedia = { viewModel.controlMedia("play_pause") },
                    onNextMedia = { viewModel.controlMedia("next") },
                    onVolumeChange = { vol -> viewModel.controlMedia("volume", volume = vol) },
                    onStartZone = { mode, mins -> viewModel.controlZone("start", mode = mode, durationMinutes = mins) },
                    onPauseZone = { viewModel.controlZone("pause") },
                    onResetZone = { viewModel.controlZone("reset") },
                    onRunProtocol = viewModel::triggerProtocol,
                    onSendCommand = { txt -> viewModel.sendRemoteInput(txt, mode = "command") },
                    onCopyClipboard = { txt -> viewModel.sendRemoteInput(txt, mode = "clipboard") },
                    onOpenUrl = { url -> viewModel.sendRemoteInput(url, mode = "open_url") },
                    onToggleNotificationsCollapsed = viewModel::toggleNotificationsCollapsed,
                    onClearNotifications = viewModel::clearNotifications,
                    onToggleChatVisibility = viewModel::toggleChatVisibility,
                    onResolveApproval = viewModel::resolveApproval,
                    onTogglePilotMode = viewModel::togglePilotMode,
                    onOpenAccessibilitySettings = {
                        startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                    },
                    onBannerDismissed = viewModel::dismissBanner
                )
            }
        }
    }

    override fun onStart() {
        super.onStart()
        viewModel.startDiscovery()
    }

    override fun onResume() {
        super.onResume()
        viewModel.refreshPilotStatus()
    }

    override fun onStop() {
        super.onStop()
        viewModel.stopDiscovery()
    }
}

@Composable
private fun OctaviaRemoteHudScreen(
    state: OctaviaUiState,
    onRefreshDiscovery: () -> Unit,
    onTestAndReconnect: (String, ConnectionMode) -> Unit,
    onClearHealthResult: () -> Unit,
    onPair: (String) -> Unit,
    onUnpair: () -> Unit,
    onPrevMedia: () -> Unit,
    onPlayPauseMedia: () -> Unit,
    onNextMedia: () -> Unit,
    onVolumeChange: (Int) -> Unit,
    onStartZone: (String, Int) -> Unit,
    onPauseZone: () -> Unit,
    onResetZone: () -> Unit,
    onRunProtocol: (String) -> Unit,
    onSendCommand: (String) -> Unit,
    onCopyClipboard: (String) -> Unit,
    onOpenUrl: (String) -> Unit,
    onToggleNotificationsCollapsed: () -> Unit,
    onClearNotifications: () -> Unit,
    onToggleChatVisibility: () -> Unit,
    onResolveApproval: (String, Boolean) -> Unit,
    onTogglePilotMode: () -> Unit,
    onOpenAccessibilitySettings: () -> Unit,
    onBannerDismissed: () -> Unit
) {
    val snackbarHostState = remember { SnackbarHostState() }
    var showRemoteSettings by rememberSaveable { mutableStateOf(false) }

    LaunchedEffect(state.statusBanner) {
        val msg = state.statusBanner
        if (!msg.isNullOrBlank()) {
            snackbarHostState.showSnackbar(msg)
            onBannerDismissed()
        }
    }

    if (showRemoteSettings) {
        RemoteSettingsDialog(
            currentTailscaleUrl = state.tailscaleUrl,
            currentMode = state.connectionMode,
            isTesting = state.isTestingConnection,
            lastTestResult = state.lastHealthCheck,
            onTestAndReconnect = onTestAndReconnect,
            onDismiss = {
                showRemoteSettings = false
                onClearHealthResult()
            },
            isPilotEnabled = state.isPilotEnabled,
            isPilotServiceActive = state.isPilotServiceActive,
            onTogglePilotMode = onTogglePilotMode,
            onOpenAccessibilitySettings = onOpenAccessibilitySettings
        )
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(OctaviaObsidian)
    ) {
        // Sfondo HUD PC: leggera griglia ciano + bagliore ambientale ciano in alto / ambra in basso
        Canvas(modifier = Modifier.fillMaxSize()) {
            val step = 38.dp.toPx()
            val gridColor = OctaviaCyan.copy(alpha = 0.03f)
            var x = 0f
            while (x < size.width) {
                drawLine(gridColor, Offset(x, 0f), Offset(x, size.height), strokeWidth = 1f)
                x += step
            }
            var y = 0f
            while (y < size.height) {
                drawLine(gridColor, Offset(0f, y), Offset(size.width, y), strokeWidth = 1f)
                y += step
            }
            drawRect(
                brush = Brush.radialGradient(
                    colors = listOf(OctaviaCyan.copy(alpha = 0.085f), Color.Transparent),
                    center = Offset(size.width * 0.5f, 0f),
                    radius = size.width * 0.9f
                )
            )
            drawRect(
                brush = Brush.radialGradient(
                    colors = listOf(OctaviaAmber.copy(alpha = 0.06f), Color.Transparent),
                    center = Offset(size.width * 0.85f, size.height),
                    radius = size.width * 0.85f
                )
            )
        }

        Scaffold(
            modifier = Modifier.fillMaxSize(),
            containerColor = Color.Transparent,
            snackbarHost = {
                SnackbarHost(hostState = snackbarHostState) { data ->
                    val shape = CutCornerShape(7.dp)
                    Snackbar(
                        snackbarData = data,
                        shape = shape,
                        containerColor = OctaviaCard,
                        contentColor = OctaviaTextPrimary,
                        modifier = Modifier
                            .padding(horizontal = 12.dp, vertical = 6.dp)
                            .border(1.dp, OctaviaAmberBorder, shape)
                    )
                }
            }
        ) { innerPadding ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding)
                    .imePadding()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 16.dp, vertical = 14.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp)
            ) {
                ConnectionHeader(
                    discoveryState = state.discoveryState,
                    connectionMode = state.connectionMode,
                    isPaired = state.isPaired,
                    onRefreshDiscovery = onRefreshDiscovery,
                    onOpenRemoteSettings = { showRemoteSettings = true },
                    onUnpair = onUnpair
                )

                if (!state.isPaired) {
                    PairingScreen(
                        discoveryState = state.discoveryState,
                        isPairing = state.isPairing,
                        error = state.pairingError,
                        onPair = onPair
                    )
                } else {
                    ApprovalBannerCard(
                        approvals = state.pendingApprovals,
                        onResolve = onResolveApproval
                    )

                    TelemetryCard(telemetry = state.telemetry)

                    MediaControllerCard(
                        media = state.media,
                        onPrev = onPrevMedia,
                        onPlayPause = onPlayPauseMedia,
                        onNext = onNextMedia,
                        onVolumeChange = onVolumeChange
                    )

                    ProtocolsZoneCard(
                        zone = state.zone,
                        onStartZone = onStartZone,
                        onPauseZone = onPauseZone,
                        onResetZone = onResetZone,
                        onRunProtocol = onRunProtocol
                    )

                    StackedChannelsSection(
                        notifications = state.notifications,
                        unreadNotifications = state.unreadNotifications,
                        isNotificationsCollapsed = state.isNotificationsCollapsed,
                        chatMessages = state.chatMessages,
                        isChatVisible = state.isChatVisible,
                        onToggleNotificationsCollapsed = onToggleNotificationsCollapsed,
                        onClearNotifications = onClearNotifications,
                        onToggleChatVisibility = onToggleChatVisibility
                    )

                    QuickCommandBar(
                        onSendCommand = onSendCommand,
                        onCopyToPcClipboard = onCopyClipboard,
                        onOpenUrlOnPc = onOpenUrl
                    )
                }
            }
        }
    }
}
