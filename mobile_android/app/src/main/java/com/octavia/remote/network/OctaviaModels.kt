package com.octavia.remote.network

enum class ConnectionMode(val label: String) {
    AUTO("Auto"),
    LOCAL_ONLY("Solo Locale"),
    REMOTE_ONLY("Solo Remoto");

    companion object {
        fun fromStored(raw: String?): ConnectionMode =
            entries.firstOrNull { it.name.equals(raw?.trim(), ignoreCase = true) } ?: AUTO
    }
}

data class HealthCheckResult(
    val reachable: Boolean,
    val latencyMs: Long,
    val isRemote: Boolean = false,
    val detail: String = ""
)

data class DiscoveredServer(
    val serviceName: String,
    val host: String,
    val port: Int,
    val useHttps: Boolean = false,
    val isRemote: Boolean = false
) {
    val baseUrl: String
        get() {
            val scheme = if (useHttps) "https" else "http"
            return "$scheme://$host:$port"
        }
}

data class BatteryInfo(
    val percent: Float,
    val plugged: Boolean
)

data class ZoneState(
    val state: String = "IDLE",
    val mode: String = "light",
    val timeLeftSeconds: Int = 0,
    val totalDurationSeconds: Int = 0,
    val running: Boolean = false,
    val cyclesCompleted: Int = 0
) {
    val formattedRemaining: String
        get() {
            val safe = timeLeftSeconds.coerceAtLeast(0)
            val m = safe / 60
            val s = safe % 60
            return "%02d:%02d".format(m, s)
        }

    val isActive: Boolean
        get() = state != "IDLE" && running
}

data class TelemetryData(
    val cpuPercent: Float = 0f,
    val ramPercent: Float = 0f,
    val ramUsedGb: Float = 0f,
    val ramTotalGb: Float = 0f,
    val cpuTempC: Float? = null,
    val gpuPercent: Float? = null,
    val gpuTempC: Float? = null,
    val battery: BatteryInfo? = null,
    val uptime: String = "",
    val musicState: String = "STOPPED",
    val voiceSpeaking: Boolean = false,
    val zoneState: ZoneState = ZoneState()
)

data class MediaState(
    val title: String = "",
    val artist: String = "",
    val durationStr: String = "0:00",
    val state: String = "STOPPED",
    val volume: Int = 80
) {
    val isPlaying: Boolean
        get() = state.equals("PLAYING", ignoreCase = true)
}

data class RemoteCommandResult(
    val ok: Boolean,
    val mode: String,
    val message: String
)

enum class FeedTab(val label: String) {
    DIALOGO("Dialogo"),
    NOTIFICHE("Notifiche")
}

data class ChatMessageItem(
    val id: String,
    val speaker: String,
    val text: String,
    val time: String
) {
    val isUser: Boolean
        get() = speaker.equals("user", ignoreCase = true) || speaker.equals("tu", ignoreCase = true)
}

data class NotificationItem(
    val id: String,
    val category: String,
    val text: String,
    val time: String,
    val ts: String = ""
)

data class PendingApproval(
    val request_id: String,
    val action: String,
    val details: String = "",
    val created_at: Double = 0.0,
    val expires_at: Double = 0.0,
    val status: String = "pending"
)

data class ApprovalResolveRequest(
    val approved: Boolean,
    val resolved_by: String = "android"
)

