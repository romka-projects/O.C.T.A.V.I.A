package com.octavia.remote.network

import com.octavia.remote.auth.AuthRepository
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

class UnauthorizedException(message: String = "Sessione scaduta o non autorizzata") : Exception(message)

/**
 * Client HTTP tipizzato per gli endpoint REST di `dashboard/server.py`.
 * Tutte le richieste autenticate includono `Authorization: Bearer <device_token>`.
 */
class OctaviaApiClient(
    private val authRepository: AuthRepository
) {
    private val client get() = authRepository.httpClient

    /**
     * Health-check rapido (timeout configurabile, default 4s) verso `/api/health` con fallback
     * su `/api/telemetry`. Restituisce raggiungibilità e latenza misurata in millisecondi.
     */
    suspend fun checkHealth(
        server: DiscoveredServer,
        timeoutMs: Long = 4000L
    ): HealthCheckResult = withContext(Dispatchers.IO) {
        val probeClient = client.newBuilder()
            .connectTimeout(timeoutMs, TimeUnit.MILLISECONDS)
            .readTimeout(timeoutMs, TimeUnit.MILLISECONDS)
            .writeTimeout(timeoutMs, TimeUnit.MILLISECONDS)
            .callTimeout(timeoutMs, TimeUnit.MILLISECONDS)
            .build()

        val token = authRepository.getDeviceToken()
        val endpoints = listOf("/api/health", "/api/telemetry")
        var lastErr = "Nessuna risposta dal PC."

        for (ep in endpoints) {
            val startNs = System.nanoTime()
            try {
                val reqBuilder = Request.Builder()
                    .url("${server.baseUrl}$ep")
                    .get()
                if (!token.isNullOrBlank()) {
                    reqBuilder.header("Authorization", "Bearer $token")
                }
                probeClient.newCall(reqBuilder.build()).execute().use { resp ->
                    val latencyMs = ((System.nanoTime() - startNs) / 1_000_000L).coerceAtLeast(1L)
                    // 200 OK oppure 401 su /api/telemetry confermano che il server Octavia è vivo e raggiungibile
                    if (resp.isSuccessful || (ep == "/api/telemetry" && resp.code == 401)) {
                        return@withContext HealthCheckResult(
                            reachable = true,
                            latencyMs = latencyMs,
                            isRemote = server.isRemote,
                            detail = if (server.isRemote) "Remoto (Tailscale)" else "LAN Locale"
                        )
                    }
                    if (resp.code != 404) {
                        lastErr = "HTTP ${resp.code} su $ep"
                    }
                }
            } catch (exc: Exception) {
                lastErr = exc.message ?: "Timeout connessione (${timeoutMs}ms)"
            }
        }

        HealthCheckResult(
            reachable = false,
            latencyMs = timeoutMs,
            isRemote = server.isRemote,
            detail = lastErr
        )
    }

    suspend fun getTelemetry(server: DiscoveredServer): Result<TelemetryData> =
        authorizedGet(server, "/api/telemetry") { json ->
            val batObj = json.optJSONObject("battery")
            val battery = batObj?.let {
                BatteryInfo(
                    percent = it.optDouble("percent", 0.0).toFloat(),
                    plugged = it.optBoolean("plugged", false)
                )
            }
            val mods = json.optJSONObject("modules")
            val zoneObj = mods?.optJSONObject("zone_timer")
            TelemetryData(
                cpuPercent = json.optDouble("cpu_percent", 0.0).toFloat(),
                ramPercent = json.optDouble("ram_percent", 0.0).toFloat(),
                ramUsedGb = json.optDouble("ram_used_gb", 0.0).toFloat(),
                ramTotalGb = json.optDouble("ram_total_gb", 0.0).toFloat(),
                cpuTempC = if (json.isNull("cpu_temp_c")) null else json.optDouble("cpu_temp_c").toFloat(),
                gpuPercent = if (json.isNull("gpu_percent")) null else json.optDouble("gpu_percent").toFloat(),
                gpuTempC = if (json.isNull("gpu_temp_c")) null else json.optDouble("gpu_temp_c").toFloat(),
                battery = battery,
                uptime = json.optString("uptime", ""),
                musicState = mods?.optString("music", "STOPPED") ?: "STOPPED",
                voiceSpeaking = mods?.optBoolean("voice_speaking", false) ?: false,
                zoneState = parseZoneState(zoneObj)
            )
        }

    suspend fun getMediaState(server: DiscoveredServer): Result<MediaState> =
        authorizedGet(server, "/api/media/state") { json ->
            MediaState(
                title = json.optString("title", ""),
                artist = json.optString("artist", ""),
                durationStr = json.optString("duration_str", "0:00"),
                state = json.optString("state", "STOPPED"),
                volume = json.optInt("volume", 80)
            )
        }

    suspend fun controlMedia(
        server: DiscoveredServer,
        action: String,
        volume: Int? = null
    ): Result<MediaState> {
        val body = JSONObject().apply {
            put("action", action)
            if (volume != null) put("volume", volume.coerceIn(0, 100))
        }
        return authorizedPost(server, "/api/media/control", body) { json ->
            val track = json.optJSONObject("track")
            MediaState(
                title = track?.optString("title", "").orEmpty(),
                artist = track?.optString("artist", "").orEmpty(),
                durationStr = track?.optString("duration_str", "0:00") ?: "0:00",
                state = json.optString("state", "STOPPED"),
                volume = json.optInt("volume", 80)
            )
        }
    }

    suspend fun getZoneState(server: DiscoveredServer): Result<ZoneState> =
        authorizedGet(server, "/api/zone/state") { json ->
            parseZoneState(json)
        }

    suspend fun controlZone(
        server: DiscoveredServer,
        action: String,
        mode: String = "light",
        durationMinutes: Int? = null
    ): Result<ZoneState> {
        val body = JSONObject().apply {
            put("action", action)
            put("mode", mode)
            if (durationMinutes != null) put("duration_minutes", durationMinutes)
        }
        return authorizedPost(server, "/api/zone/control", body) { json ->
            parseZoneState(json)
        }
    }

    /**
     * Invia un comando diretto, testo per gli appunti PC o un URL da aprire nel browser del PC.
     * `mode`: "command" | "clipboard" | "open_url"
     */
    suspend fun sendRemoteCommand(
        server: DiscoveredServer,
        text: String,
        mode: String = "command"
    ): Result<RemoteCommandResult> {
        val body = JSONObject().apply {
            put("text", text.trim())
            put("mode", mode)
        }
        return authorizedPost(server, "/api/remote/command", body) { json ->
            val ok = json.optBoolean("ok", true)
            val msg = when (mode) {
                "clipboard" -> "Copiato negli appunti del PC."
                "open_url" -> "Link aperto sul browser del PC."
                else -> "Comando inviato a Octavia."
            }
            RemoteCommandResult(ok = ok, mode = mode, message = msg)
        }
    }

    /**
     * Archivia un URL direttamente nel Second Brain / Vault di Octavia (`POST /api/links/archive`).
     */
    suspend fun archiveLink(
        server: DiscoveredServer,
        url: String,
        context: String = "",
        useAi: Boolean = true
    ): Result<RemoteCommandResult> {
        val body = JSONObject().apply {
            put("url", url.trim())
            if (context.isNotBlank()) put("context", context.trim())
            put("use_ai", useAi)
        }
        return authorizedPost(server, "/api/links/archive", body) { json ->
            val ok = json.optBoolean("ok", true)
            val cat = json.optString("category", "Generico")
            RemoteCommandResult(
                ok = ok,
                mode = "archive_link",
                message = "Link archiviato nel Vault [$cat]."
            )
        }
    }

    suspend fun getNotifications(server: DiscoveredServer): Result<List<NotificationItem>> =
        authorizedGet(server, "/api/notifications") { json ->
            val arr = json.optJSONArray("notifications")
            buildList {
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val obj = arr.optJSONObject(i) ?: continue
                        val text = obj.optString("text", "").trim()
                        if (text.isEmpty()) continue
                        add(
                            NotificationItem(
                                id = obj.optString("id", "n_$i"),
                                category = obj.optString("category", "SYSTEM").uppercase(),
                                text = text,
                                time = obj.optString("time", ""),
                                ts = obj.optString("ts", "")
                            )
                        )
                    }
                }
            }
        }

    suspend fun clearNotifications(server: DiscoveredServer): Result<Boolean> =
        authorizedPost(server, "/api/notifications/clear", JSONObject()) { json ->
            json.optBoolean("cleared", true)
        }

    suspend fun getPendingApprovals(server: DiscoveredServer): Result<List<PendingApproval>> =
        authorizedGet(server, "/api/approvals/pending") { json ->
            val arr = json.optJSONArray("approvals")
            buildList {
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val obj = arr.optJSONObject(i) ?: continue
                        val reqId = obj.optString("request_id", "").trim()
                        if (reqId.isEmpty()) continue
                        add(
                            PendingApproval(
                                request_id = reqId,
                                action = obj.optString("action", "Azione critica"),
                                details = obj.optString("details", ""),
                                created_at = obj.optDouble("created_at", 0.0),
                                expires_at = obj.optDouble("expires_at", 0.0),
                                status = obj.optString("status", "pending")
                            )
                        )
                    }
                }
            }
        }

    suspend fun resolveApproval(
        server: DiscoveredServer,
        requestId: String,
        approved: Boolean
    ): Result<Boolean> {
        val reqPayload = ApprovalResolveRequest(approved = approved, resolved_by = "android")
        val body = JSONObject().apply {
            put("approved", reqPayload.approved)
            put("resolved_by", reqPayload.resolved_by)
        }
        return authorizedPost(server, "/api/approvals/$requestId/resolve", body) { json ->
            json.optBoolean("ok", true)
        }
    }

    suspend fun getChatHistory(server: DiscoveredServer): Result<List<ChatMessageItem>> =
        authorizedGet(server, "/api/chat/history") { json ->
            val arr = json.optJSONArray("messages")
            buildList {
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val obj = arr.optJSONObject(i) ?: continue
                        val text = obj.optString("text", "").trim()
                        if (text.isEmpty()) continue
                        add(
                            ChatMessageItem(
                                id = obj.optString("id", "c_$i"),
                                speaker = obj.optString("speaker", "octavia"),
                                text = text,
                                time = obj.optString("time", "")
                            )
                        )
                    }
                }
            }
        }

    /**
     * Apre il WebSocket live verso `dashboard/server.py` (`/ws?token=...`) per ricevere in tempo reale
     * i messaggi sui canali `channel="chat"` e `channel="notification"`.
     */
    fun openWebSocket(server: DiscoveredServer, listener: WebSocketListener): WebSocket? {
        val token = authRepository.getDeviceToken() ?: return null
        val wsScheme = if (server.useHttps) "wss" else "ws"
        val encoded = URLEncoder.encode(token, "UTF-8")
        val req = Request.Builder()
            .url("$wsScheme://${server.host}:${server.port}/ws?token=$encoded")
            .build()
        return client.newWebSocket(req, listener)
    }

    private suspend fun <T> authorizedGet(
        server: DiscoveredServer,
        path: String,
        parser: (JSONObject) -> T
    ): Result<T> = withContext(Dispatchers.IO) {
        val token = authRepository.getDeviceToken()
            ?: return@withContext Result.failure(UnauthorizedException())
        try {
            val req = Request.Builder()
                .url("${server.baseUrl}$path")
                .header("Authorization", "Bearer $token")
                .get()
                .build()
            executeAndParse(req, parser)
        } catch (exc: Exception) {
            Result.failure(exc)
        }
    }

    private suspend fun <T> authorizedPost(
        server: DiscoveredServer,
        path: String,
        payload: JSONObject,
        parser: (JSONObject) -> T
    ): Result<T> = withContext(Dispatchers.IO) {
        val token = authRepository.getDeviceToken()
            ?: return@withContext Result.failure(UnauthorizedException())
        try {
            val req = Request.Builder()
                .url("${server.baseUrl}$path")
                .header("Authorization", "Bearer $token")
                .post(payload.toString().toRequestBody(JSON_MEDIA_TYPE))
                .build()
            executeAndParse(req, parser)
        } catch (exc: Exception) {
            Result.failure(exc)
        }
    }

    private fun <T> executeAndParse(request: Request, parser: (JSONObject) -> T): Result<T> {
        client.newCall(request).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (resp.code == 401) {
                return Result.failure(UnauthorizedException())
            }
            if (!resp.isSuccessful) {
                val err = runCatching { JSONObject(raw).optString("error") }.getOrNull()
                return Result.failure(IllegalStateException(err?.takeIf { it.isNotBlank() } ?: "Errore HTTP ${resp.code}"))
            }
            val json = if (raw.isBlank()) JSONObject() else JSONObject(raw)
            return Result.success(parser(json))
        }
    }

    private fun parseZoneState(obj: JSONObject?): ZoneState {
        if (obj == null) return ZoneState()
        return ZoneState(
            state = obj.optString("state", "IDLE"),
            mode = obj.optString("mode", "light"),
            timeLeftSeconds = obj.optInt("time_left", 0),
            totalDurationSeconds = obj.optInt("total_duration", 0),
            running = obj.optBoolean("running", false),
            cyclesCompleted = obj.optInt("cycles_completed", 0)
        )
    }

    companion object {
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()
    }
}
