package com.octavia.remote.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.octavia.remote.OctaviaApp
import com.octavia.remote.discovery.DiscoveryState
import com.octavia.remote.network.ChatMessageItem
import com.octavia.remote.network.ConnectionMode
import com.octavia.remote.network.DiscoveredServer
import com.octavia.remote.network.FeedTab
import com.octavia.remote.network.HealthCheckResult
import com.octavia.remote.network.MediaState
import com.octavia.remote.network.NotificationItem
import com.octavia.remote.network.PendingApproval
import com.octavia.remote.network.TelemetryData
import com.octavia.remote.network.UnauthorizedException
import com.octavia.remote.network.ZoneState
import com.octavia.remote.pilot.PilotDecision
import com.octavia.remote.pilot.PilotService
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class OctaviaUiState(
    val discoveryState: DiscoveryState = DiscoveryState.Searching(),
    val connectionMode: ConnectionMode = ConnectionMode.AUTO,
    val tailscaleUrl: String = "",
    val isTestingConnection: Boolean = false,
    val lastHealthCheck: HealthCheckResult? = null,
    val isPaired: Boolean = false,
    val isPairing: Boolean = false,
    val pairingError: String? = null,
    val telemetry: TelemetryData = TelemetryData(),
    val media: MediaState = MediaState(),
    val zone: ZoneState = ZoneState(),
    val selectedFeedTab: FeedTab = FeedTab.DIALOGO,
    val isNotificationsCollapsed: Boolean = false,
    val isChatVisible: Boolean = true,
    val isPilotEnabled: Boolean = false,
    val isPilotServiceActive: Boolean = false,
    val chatMessages: List<ChatMessageItem> = emptyList(),
    val notifications: List<NotificationItem> = emptyList(),
    val pendingApprovals: List<PendingApproval> = emptyList(),
    val unreadNotifications: Int = 0,
    val statusBanner: String? = null
) {
    val activeServer: DiscoveredServer?
        get() = (discoveryState as? DiscoveryState.Connected)?.server
}

class OctaviaViewModel(application: Application) : AndroidViewModel(application) {

    private val app = application as OctaviaApp
    private val authRepo = app.authRepository
    private val discoveryManager = app.discoveryManager
    private val apiClient = app.apiClient

    private val _uiState = MutableStateFlow(
        OctaviaUiState(
            discoveryState = discoveryManager.state.value,
            connectionMode = authRepo.getConnectionMode(),
            tailscaleUrl = authRepo.getTailscaleUrl(),
            isPaired = authRepo.hasDeviceToken(),
            isNotificationsCollapsed = authRepo.isNotificationsCollapsed(),
            isChatVisible = authRepo.isChatVisible(),
            isPilotEnabled = authRepo.isPilotEnabled(),
            isPilotServiceActive = PilotService.isEnabled
        )
    )
    val uiState: StateFlow<OctaviaUiState> = _uiState.asStateFlow()

    private data class PendingLocalPilotAction(
        val actionId: String,
        val action: String,
        val target: String,
        val webSocket: WebSocket
    )

    private var pollingJob: Job? = null
    private var wsReconnectJob: Job? = null
    private var activeWebSocket: WebSocket? = null
    private val lastSyncedNotifIds: MutableSet<String> = java.util.concurrent.ConcurrentHashMap.newKeySet()
    private val pendingLocalPilotActions: MutableMap<String, PendingLocalPilotAction> =
        java.util.concurrent.ConcurrentHashMap()

    init {
        viewModelScope.launch {
            discoveryManager.state.collect { dState ->
                _uiState.update { it.copy(discoveryState = dState) }
                if (dState is DiscoveryState.Connected && _uiState.value.isPaired) {
                    startLivePolling(dState.server)
                } else {
                    stopLivePolling()
                }
            }
        }
    }

    fun startDiscovery() {
        discoveryManager.startDiscovery()
    }

    fun stopDiscovery() {
        discoveryManager.stopDiscovery()
        stopLivePolling()
    }

    fun refreshDiscovery() {
        discoveryManager.restartDiscovery()
        showBanner("Verifica connessione (${_uiState.value.connectionMode.label})...")
    }

    /**
     * Salva `tailscaleUrl` e `connectionMode`, esegue immediatamente il test di connessione
     * e pubblica la latenza in millisecondi nella finestra Impostazioni.
     */
    fun testAndReconnect(rawTailscaleUrl: String, mode: ConnectionMode) {
        viewModelScope.launch {
            _uiState.update { it.copy(isTestingConnection = true, lastHealthCheck = null) }

            val clean = rawTailscaleUrl.trim()
            if (clean.isEmpty()) {
                authRepo.saveTailscaleUrl("")
            } else {
                val parsed = authRepo.saveTailscaleUrl(clean)
                if (parsed == null) {
                    _uiState.update {
                        it.copy(
                            isTestingConnection = false,
                            lastHealthCheck = HealthCheckResult(
                                reachable = false,
                                latencyMs = 0L,
                                isRemote = true,
                                detail = "URL Tailscale non valido"
                            )
                        )
                    }
                    return@launch
                }
            }

            authRepo.saveConnectionMode(mode)
            _uiState.update {
                it.copy(
                    tailscaleUrl = authRepo.getTailscaleUrl(),
                    connectionMode = mode
                )
            }

            val result = discoveryManager.testAndReconnect()
            _uiState.update {
                it.copy(
                    isTestingConnection = false,
                    lastHealthCheck = result
                )
            }
            if (result.reachable) {
                showBanner("Connesso (${result.detail}) • ${result.latencyMs} ms")
            } else {
                showBanner("PC non raggiungibile: ${result.detail}")
            }
        }
    }

    fun clearLastHealthCheck() {
        _uiState.update { it.copy(lastHealthCheck = null) }
    }

    fun pairWithPin(pin: String) {
        val server = _uiState.value.activeServer
        if (server == null) {
            _uiState.update { it.copy(pairingError = "Attendi che Octavia PC sia connesso in LAN o via Tailscale.") }
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(isPairing = true, pairingError = null) }
            val result = authRepo.pairDevice(server, pin)
            result.fold(
                onSuccess = {
                    _uiState.update { it.copy(isPaired = true, isPairing = false, pairingError = null) }
                    showBanner("Dispositivo associato a ${server.serviceName}.")
                    startLivePolling(server)
                },
                onFailure = { err ->
                    _uiState.update {
                        it.copy(
                            isPairing = false,
                            pairingError = err.message ?: "Errore durante il pairing."
                        )
                    }
                }
            )
        }
    }

    fun unpair() {
        stopLivePolling()
        authRepo.clearDeviceToken()
        _uiState.update { it.copy(isPaired = false, pairingError = null) }
        showBanner("Dispositivo disassociato.")
    }

    fun controlMedia(action: String, volume: Int? = null) {
        val server = _uiState.value.activeServer ?: return
        viewModelScope.launch {
            apiClient.controlMedia(server, action, volume).fold(
                onSuccess = { updated ->
                    _uiState.update {
                        it.copy(
                            media = updated.copy(
                                title = updated.title.ifBlank { it.media.title },
                                artist = updated.artist.ifBlank { it.media.artist }
                            )
                        )
                    }
                },
                onFailure = { handleApiError(it) }
            )
        }
    }

    fun controlZone(action: String, mode: String = "intense", durationMinutes: Int? = null) {
        val server = _uiState.value.activeServer ?: return
        viewModelScope.launch {
            apiClient.controlZone(server, action, mode, durationMinutes).fold(
                onSuccess = { z ->
                    _uiState.update { it.copy(zone = z) }
                    val label = when (action) {
                        "start" -> "Timer Z.O.N.E. avviato (${durationMinutes ?: if (mode == "intense") 45 else 25} min)."
                        "pause" -> if (z.running) "Timer Z.O.N.E. ripreso." else "Timer Z.O.N.E. in pausa."
                        else -> "Timer Z.O.N.E. azzerato."
                    }
                    showBanner(label)
                },
                onFailure = { handleApiError(it) }
            )
        }
    }

    fun triggerProtocol(protocolPhrase: String) {
        sendRemoteInput(protocolPhrase, mode = "command")
    }

    fun toggleNotificationsCollapsed() {
        _uiState.update { state ->
            val nextCollapsed = !state.isNotificationsCollapsed
            authRepo.saveNotificationsCollapsed(nextCollapsed)
            state.copy(
                isNotificationsCollapsed = nextCollapsed,
                unreadNotifications = if (!nextCollapsed) 0 else state.unreadNotifications
            )
        }
    }

    fun toggleChatVisibility() {
        _uiState.update { state ->
            val nextVisible = !state.isChatVisible
            authRepo.saveChatVisible(nextVisible)
            state.copy(isChatVisible = nextVisible)
        }
    }

    fun togglePilotMode() {
        _uiState.update { state ->
            val nextEnabled = !state.isPilotEnabled
            authRepo.savePilotEnabled(nextEnabled)
            state.copy(
                isPilotEnabled = nextEnabled,
                isPilotServiceActive = PilotService.isEnabled
            )
        }
        val active = PilotService.isEnabled
        val enabled = _uiState.value.isPilotEnabled
        showBanner(
            when {
                enabled && active -> "Pilot Mode attivato."
                enabled && !active -> "Pilot Mode attivo: abilita il servizio in Impostazioni Accessibilità."
                else -> "Pilot Mode disattivato."
            }
        )
    }

    fun refreshPilotStatus() {
        _uiState.update { it.copy(isPilotServiceActive = PilotService.isEnabled) }
    }

    fun selectFeedTab(tab: FeedTab) {
        _uiState.update { state ->
            state.copy(
                selectedFeedTab = tab,
                unreadNotifications = if (tab == FeedTab.NOTIFICHE) 0 else state.unreadNotifications
            )
        }
    }

    fun clearNotifications() {
        val server = _uiState.value.activeServer
        _uiState.update { it.copy(notifications = emptyList(), unreadNotifications = 0) }
        lastSyncedNotifIds.clear()
        if (server == null) return
        viewModelScope.launch {
            apiClient.clearNotifications(server).onFailure { handleApiError(it) }
        }
    }

    fun resolveApproval(requestId: String, approved: Boolean) {
        val localPilot = pendingLocalPilotActions.remove(requestId)
        if (localPilot != null) {
            _uiState.update { state ->
                state.copy(
                    pendingApprovals = state.pendingApprovals.filterNot { it.request_id == requestId }
                )
            }
            viewModelScope.launch {
                val (ok, output) = if (!approved) {
                    false to "Azione Pilot '${localPilot.action}' rifiutata dall'utente su Android."
                } else {
                    val svc = PilotService.instance
                    if (!_uiState.value.isPilotEnabled || svc == null) {
                        false to "Pilot Mode non disponibile al momento della conferma."
                    } else {
                        runCatching {
                            val outcome = svc.executeActionDetailed(
                                localPilot.action,
                                localPilot.target,
                                bypassConfirm = true
                            )
                            outcome.ok to outcome.output
                        }.getOrElse { err -> false to "Errore Pilot: ${err.message}" }
                    }
                }
                val reply = JSONObject().apply {
                    put("type", "pilot_result")
                    put("action_id", localPilot.actionId)
                    put("action", localPilot.action)
                    put("ok", ok)
                    put("output", output)
                }
                localPilot.webSocket.send(reply.toString())
                showBanner(if (approved) output else "Azione Pilot rifiutata.")
            }
            return
        }

        val server = _uiState.value.activeServer ?: return
        viewModelScope.launch {
            apiClient.resolveApproval(server, requestId, approved).fold(
                onSuccess = {
                    _uiState.update { state ->
                        state.copy(
                            pendingApprovals = state.pendingApprovals.filterNot { it.request_id == requestId }
                        )
                    }
                    showBanner(if (approved) "Azione approvata da remoto." else "Azione rifiutata.")
                },
                onFailure = { handleApiError(it) }
            )
        }
    }

    fun sendRemoteInput(text: String, mode: String = "command") {
        val clean = text.trim()
        if (clean.isEmpty()) return
        val server = _uiState.value.activeServer ?: run {
            showBanner("Octavia PC non connesso.")
            return
        }
        if (mode == "command") {
            val hhmm = SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date())
            val localItem = ChatMessageItem(
                id = "local_${System.currentTimeMillis()}",
                speaker = "user",
                text = clean,
                time = hhmm
            )
            _uiState.update { it.copy(chatMessages = (it.chatMessages + localItem).takeLast(100)) }
        }
        viewModelScope.launch {
            apiClient.sendRemoteCommand(server, clean, mode).fold(
                onSuccess = { res -> showBanner(res.message) },
                onFailure = { handleApiError(it) }
            )
        }
    }

    fun dismissBanner() {
        _uiState.update { it.copy(statusBanner = null) }
    }

    private fun startLivePolling(server: DiscoveredServer) {
        pollingJob?.cancel()
        connectWebSocket(server)
        pollingJob = viewModelScope.launch {
            // Caricamento iniziale di Dialogo e Notifiche
            apiClient.getChatHistory(server).onSuccess { msgs ->
                if (msgs.isNotEmpty()) {
                    _uiState.update { it.copy(chatMessages = msgs) }
                }
            }
            while (isActive && _uiState.value.isPaired) {
                apiClient.getTelemetry(server).fold(
                    onSuccess = { tel ->
                        _uiState.update { it.copy(telemetry = tel, zone = tel.zoneState) }
                    },
                    onFailure = { handleApiError(it, silent = true) }
                )
                apiClient.getMediaState(server).onSuccess { media ->
                    _uiState.update { it.copy(media = media) }
                }
                apiClient.getNotifications(server).onSuccess { items ->
                    val newOnes = items.count { it.id !in lastSyncedNotifIds }
                    lastSyncedNotifIds.clear()
                    lastSyncedNotifIds.addAll(items.map { it.id })
                    _uiState.update { state ->
                        val addUnread = if (state.isNotificationsCollapsed) newOnes else 0
                        state.copy(
                            notifications = items,
                            unreadNotifications = (state.unreadNotifications + addUnread).coerceAtMost(99)
                        )
                    }
                }
                apiClient.getPendingApprovals(server).onSuccess { pending ->
                    _uiState.update { state ->
                        val localPending = state.pendingApprovals.filter {
                            it.request_id.startsWith("pilot_local_") &&
                                pendingLocalPilotActions.containsKey(it.request_id)
                        }
                        state.copy(pendingApprovals = localPending + pending)
                    }
                }
                delay(2500L)
            }
        }
    }

    private fun connectWebSocket(server: DiscoveredServer, retryDelayMs: Long = 2000L) {
        wsReconnectJob?.cancel()
        activeWebSocket?.close(1000, "reconnect")
        activeWebSocket = apiClient.openWebSocket(
            server,
            object : WebSocketListener() {
                override fun onFailure(webSocket: WebSocket, t: Throwable, response: okhttp3.Response?) {
                    if (activeWebSocket !== webSocket || !_uiState.value.isPaired) return
                    wsReconnectJob?.cancel()
                    wsReconnectJob = viewModelScope.launch {
                        delay(retryDelayMs)
                        val cur = (_uiState.value.discoveryState as? DiscoveryState.Connected)?.server ?: server
                        if (_uiState.value.isPaired) {
                            connectWebSocket(cur, (retryDelayMs * 2).coerceAtMost(15000L))
                        }
                    }
                }

                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                    if (activeWebSocket !== webSocket || code == 1000 || code == 4001 || !_uiState.value.isPaired) return
                    wsReconnectJob?.cancel()
                    wsReconnectJob = viewModelScope.launch {
                        delay(retryDelayMs)
                        val cur = (_uiState.value.discoveryState as? DiscoveryState.Connected)?.server ?: server
                        if (_uiState.value.isPaired) {
                            connectWebSocket(cur, (retryDelayMs * 2).coerceAtMost(15000L))
                        }
                    }
                }

                override fun onMessage(webSocket: WebSocket, text: String) {
                    val obj = runCatching { JSONObject(text) }.getOrNull() ?: return
                    val type = obj.optString("type", "").lowercase()
                    val channel = obj.optString("channel", "").lowercase()
                    if (type == "notifications_cleared") {
                        lastSyncedNotifIds.clear()
                        _uiState.update { it.copy(notifications = emptyList(), unreadNotifications = 0) }
                        return
                    }
                    if (type == "approval_requested") {
                        val reqId = obj.optString("request_id", "").trim()
                        if (reqId.isNotEmpty()) {
                            val item = PendingApproval(
                                request_id = reqId,
                                action = obj.optString("action", "Azione critica"),
                                details = obj.optString("details", ""),
                                created_at = obj.optDouble("created_at", 0.0),
                                expires_at = obj.optDouble("expires_at", 0.0),
                                status = obj.optString("status", "pending")
                            )
                            _uiState.update { state ->
                                val filtered = state.pendingApprovals.filterNot { it.request_id == reqId }
                                state.copy(pendingApprovals = filtered + item)
                            }
                        }
                        return
                    }
                    if (type == "approval_resolved") {
                        val reqId = obj.optString("request_id", "").trim()
                        if (reqId.isNotEmpty()) {
                            _uiState.update { state ->
                                state.copy(
                                    pendingApprovals = state.pendingApprovals.filterNot { it.request_id == reqId }
                                )
                            }
                        }
                        return
                    }
                    if (type == "pilot_action") {
                        val actionId = obj.optString("action_id", "")
                        val pilotAction = obj.optString("action", "").trim()
                        val target = obj.optString("target", "").trim()
                        viewModelScope.launch {
                            val svc = PilotService.instance
                            val allowed = _uiState.value.isPilotEnabled && svc != null
                            if (!allowed) {
                                val errMsg = if (!_uiState.value.isPilotEnabled) {
                                    "Pilot Mode disattivato sull'app Android."
                                } else {
                                    "Servizio di Accessibilità PilotService non abilitato su Android."
                                }
                                val reply = JSONObject().apply {
                                    put("type", "pilot_result")
                                    put("action_id", actionId)
                                    put("action", pilotAction)
                                    put("ok", false)
                                    put("output", errMsg)
                                }
                                webSocket.send(reply.toString())
                                _uiState.update { it.copy(isPilotServiceActive = PilotService.isEnabled) }
                                return@launch
                            }

                            val outcome = runCatching { svc!!.executeActionDetailed(pilotAction, target) }
                                .getOrElse { err ->
                                    com.octavia.remote.pilot.PilotActionOutcome(
                                        ok = false,
                                        output = "Errore Pilot: ${err.message}"
                                    )
                                }

                            if (outcome.decision == PilotDecision.REQUIRE_CONFIRM) {
                                val localReqId = "pilot_local_${actionId.ifBlank { System.currentTimeMillis().toString() }}"
                                val nowSec = System.currentTimeMillis() / 1000.0
                                pendingLocalPilotActions[localReqId] = PendingLocalPilotAction(
                                    actionId = actionId,
                                    action = pilotAction,
                                    target = target,
                                    webSocket = webSocket
                                )
                                val detailsText = buildString {
                                    append(outcome.output)
                                    if (outcome.packageName.isNotBlank()) {
                                        append(" [")
                                        append(outcome.packageName)
                                        append("]")
                                    }
                                }
                                val approvalItem = PendingApproval(
                                    request_id = localReqId,
                                    action = "Pilot: $pilotAction",
                                    details = detailsText,
                                    created_at = nowSec,
                                    expires_at = nowSec + 30.0,
                                    status = "pending"
                                )
                                _uiState.update { state ->
                                    val filtered = state.pendingApprovals.filterNot { it.request_id == localReqId }
                                    state.copy(
                                        pendingApprovals = filtered + approvalItem,
                                        isPilotServiceActive = PilotService.isEnabled
                                    )
                                }
                                showBanner("Conferma richiesta per Pilot: '$target'")

                                viewModelScope.launch {
                                    delay(30_000L)
                                    val expired = pendingLocalPilotActions.remove(localReqId)
                                    if (expired != null) {
                                        _uiState.update { state ->
                                            state.copy(
                                                pendingApprovals = state.pendingApprovals.filterNot {
                                                    it.request_id == localReqId
                                                }
                                            )
                                        }
                                        val timeoutReply = JSONObject().apply {
                                            put("type", "pilot_result")
                                            put("action_id", expired.actionId)
                                            put("action", expired.action)
                                            put("ok", false)
                                            put("output", "Timeout conferma locale Pilot scaduto.")
                                        }
                                        expired.webSocket.send(timeoutReply.toString())
                                    }
                                }
                                return@launch
                            }

                            if (outcome.decision == PilotDecision.DENY) {
                                showBanner(outcome.output)
                            }

                            val reply = JSONObject().apply {
                                put("type", "pilot_result")
                                put("action_id", actionId)
                                put("action", pilotAction)
                                put("ok", outcome.ok)
                                put("output", outcome.output)
                            }
                            webSocket.send(reply.toString())
                            _uiState.update { it.copy(isPilotServiceActive = PilotService.isEnabled) }
                        }
                        return
                    }
                    val body = obj.optString("text", "").trim()
                    if (body.isEmpty()) return

                    if (channel == "notification" || type == "notification" || type == "sys") {
                        val id = obj.optString("id", "ws_${System.currentTimeMillis()}")
                        if (!lastSyncedNotifIds.add(id)) return
                        val item = NotificationItem(
                            id = id,
                            category = obj.optString("category", "SYSTEM").uppercase(),
                            text = body,
                            time = obj.optString("time", SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date())),
                            ts = obj.optString("ts", "")
                        )
                        _uiState.update { state ->
                            val inc = if (state.isNotificationsCollapsed) 1 else 0
                            state.copy(
                                notifications = (state.notifications + item).takeLast(50),
                                unreadNotifications = (state.unreadNotifications + inc).coerceAtMost(99)
                            )
                        }
                    } else if (channel == "chat" || type == "log") {
                        val item = ChatMessageItem(
                            id = obj.optString("id", "ws_c_${System.currentTimeMillis()}"),
                            speaker = obj.optString("speaker", "octavia"),
                            text = body,
                            time = obj.optString("time", SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date()))
                        )
                        _uiState.update { state ->
                            val already = state.chatMessages.any {
                                it.id == item.id || (
                                    it.id.startsWith("local_")
                                        && it.speaker.equals(item.speaker, ignoreCase = true)
                                        && it.text == item.text
                                )
                            }
                            if (already) state else state.copy(chatMessages = (state.chatMessages + item).takeLast(100))
                        }
                    }
                }
            }
        )
    }

    private fun stopLivePolling() {
        wsReconnectJob?.cancel()
        wsReconnectJob = null
        pollingJob?.cancel()
        pollingJob = null
        pendingLocalPilotActions.clear()
        _uiState.update { state ->
            state.copy(pendingApprovals = state.pendingApprovals.filterNot { it.request_id.startsWith("pilot_local_") })
        }
        activeWebSocket?.close(1000, "stopped")
        activeWebSocket = null
    }

    private fun handleApiError(err: Throwable, silent: Boolean = false) {
        if (err is UnauthorizedException) {
            stopLivePolling()
            authRepo.clearDeviceToken()
            _uiState.update {
                it.copy(
                    isPaired = false,
                    pairingError = "Sessione scaduta: inserisci nuovamente il PIN di Octavia PC."
                )
            }
        } else if (!silent) {
            showBanner(err.message ?: "Errore di comunicazione con Octavia PC.")
        }
    }

    private fun showBanner(message: String) {
        _uiState.update { it.copy(statusBanner = message) }
    }

    override fun onCleared() {
        super.onCleared()
        stopLivePolling()
    }
}
