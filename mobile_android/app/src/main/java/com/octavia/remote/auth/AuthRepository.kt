package com.octavia.remote.auth

import android.content.Context
import android.content.SharedPreferences
import android.os.Build
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.octavia.remote.network.ConnectionMode
import com.octavia.remote.network.DiscoveredServer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.net.Inet4Address
import java.net.InetAddress
import java.net.URI
import java.security.KeyStore
import java.security.SecureRandom
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager

/**
 * Repository cifrato (EncryptedSharedPreferences AES-256-GCM) per:
 * - `device_token` ottenuto dal pairing iniziale (`POST /api/auth/pair`)
 * - `tailscaleUrl` opzionale (es. `https://100.84.12.5:8000` o `https://desktop-octavia.tailxxxx.ts.net:8000`)
 * - `connectionMode` (`AUTO`, `LOCAL_ONLY`, `REMOTE_ONLY`)
 * - `OkHttpClient` configurato per certificati self-signed su LAN privata e VPN Tailscale (`100.x.y.z` / `*.ts.net`).
 */
class AuthRepository(context: Context) {

    private val appContext = context.applicationContext

    private val securePrefs: SharedPreferences by lazy {
        val masterKey = MasterKey.Builder(appContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        EncryptedSharedPreferences.create(
            appContext,
            PREFS_NAME,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }

    val httpClient: OkHttpClient by lazy { buildLanAndTailscaleOkHttpClient() }

    fun getDeviceToken(): String? =
        securePrefs.getString(KEY_DEVICE_TOKEN, null)?.takeIf { it.isNotBlank() }

    fun hasDeviceToken(): Boolean = getDeviceToken() != null

    fun saveDeviceToken(token: String) {
        securePrefs.edit().putString(KEY_DEVICE_TOKEN, token.trim()).apply()
    }

    fun clearDeviceToken() {
        securePrefs.edit().remove(KEY_DEVICE_TOKEN).apply()
    }

    // ── Modalità di connessione (AUTO / LOCAL_ONLY / REMOTE_ONLY) ───────────

    fun getConnectionMode(): ConnectionMode =
        ConnectionMode.fromStored(securePrefs.getString(KEY_CONNECTION_MODE, ConnectionMode.AUTO.name))

    fun saveConnectionMode(mode: ConnectionMode) {
        securePrefs.edit().putString(KEY_CONNECTION_MODE, mode.name).apply()
    }

    // ── Preferenze UI (visibilità Chat Dialogo e stato collasso Notifiche) ──

    fun isChatVisible(): Boolean =
        securePrefs.getBoolean(KEY_CHAT_VISIBLE, true)

    fun saveChatVisible(visible: Boolean) {
        securePrefs.edit().putBoolean(KEY_CHAT_VISIBLE, visible).apply()
    }

    fun isNotificationsCollapsed(): Boolean =
        securePrefs.getBoolean(KEY_NOTIF_COLLAPSED, false)

    fun saveNotificationsCollapsed(collapsed: Boolean) {
        securePrefs.edit().putBoolean(KEY_NOTIF_COLLAPSED, collapsed).apply()
    }

    fun isPilotEnabled(): Boolean =
        securePrefs.getBoolean(KEY_PILOT_ENABLED, false)

    fun savePilotEnabled(enabled: Boolean) {
        securePrefs.edit().putBoolean(KEY_PILOT_ENABLED, enabled).apply()
    }

    // ── Ultimo server LAN locale noto ───────────────────────────────────────

    fun saveLastServer(server: DiscoveredServer, wifiSsid: String? = null) {
        if (server.isRemote) return
        securePrefs.edit()
            .putString(KEY_LAST_NAME, server.serviceName)
            .putString(KEY_LAST_HOST, server.host)
            .putInt(KEY_LAST_PORT, server.port)
            .putBoolean(KEY_LAST_HTTPS, server.useHttps)
            .apply {
                if (!wifiSsid.isNullOrBlank()) {
                    putString(KEY_LAST_WIFI_SSID, wifiSsid)
                }
            }
            .apply()
    }

    fun getLastServer(): DiscoveredServer? {
        val host = securePrefs.getString(KEY_LAST_HOST, null)?.takeIf { it.isNotBlank() } ?: return null
        val port = securePrefs.getInt(KEY_LAST_PORT, DEFAULT_PORT)
        val name = securePrefs.getString(KEY_LAST_NAME, "Octavia PC") ?: "Octavia PC"
        val useHttps = securePrefs.getBoolean(KEY_LAST_HTTPS, false)
        return DiscoveredServer(serviceName = name, host = host, port = port, useHttps = useHttps, isRemote = false)
    }

    fun getLastWifiSsid(): String? =
        securePrefs.getString(KEY_LAST_WIFI_SSID, null)?.takeIf { it.isNotBlank() }

    // ── URL Remoto Tailscale (`tailscaleUrl`) ───────────────────────────────

    fun getTailscaleUrl(): String =
        securePrefs.getString(KEY_TAILSCALE_URL, null)
            ?.takeIf { it.isNotBlank() }
            ?: securePrefs.getString(KEY_LEGACY_REMOTE_URL, "").orEmpty().trim()

    fun saveTailscaleUrl(rawUrl: String?): DiscoveredServer? {
        val clean = rawUrl?.trim().orEmpty().trimEnd('/')
        if (clean.isEmpty()) {
            securePrefs.edit()
                .remove(KEY_TAILSCALE_URL)
                .remove(KEY_LEGACY_REMOTE_URL)
                .apply()
            return null
        }
        val parsed = parseRemoteServer(clean) ?: return null
        securePrefs.edit()
            .putString(KEY_TAILSCALE_URL, parsed.baseUrl)
            .putString(KEY_LEGACY_REMOTE_URL, parsed.baseUrl)
            .apply()
        return parsed
    }

    fun getTailscaleServer(): DiscoveredServer? = parseRemoteServer(getTailscaleUrl())

    // Alias retrocompatibili
    fun getRemoteHostUrl(): String = getTailscaleUrl()
    fun saveRemoteHostUrl(rawUrl: String?): DiscoveredServer? = saveTailscaleUrl(rawUrl)
    fun getRemoteServer(): DiscoveredServer? = getTailscaleServer()

    fun parseRemoteServer(rawUrl: String?): DiscoveredServer? {
        val trimmed = rawUrl?.trim().orEmpty().trimEnd('/')
        if (trimmed.isEmpty()) return null
        val normalized = if (trimmed.startsWith("http://", ignoreCase = true) ||
            trimmed.startsWith("https://", ignoreCase = true)
        ) {
            trimmed
        } else {
            "https://$trimmed"
        }
        return runCatching {
            val uri = URI(normalized)
            val host = uri.host?.takeIf { it.isNotBlank() } ?: return null
            val useHttps = uri.scheme.equals("https", ignoreCase = true)
            val port = if (uri.port in 1..65535) uri.port else DEFAULT_PORT
            DiscoveredServer(
                serviceName = "Octavia Tailscale",
                host = host,
                port = port,
                useHttps = useHttps,
                isRemote = true
            )
        }.getOrNull()
    }

    // ── Pairing one-time (`POST /api/auth/pair` con fallback `/login`) ──────

    suspend fun pairDevice(
        server: DiscoveredServer,
        pin: String,
        deviceName: String = "${Build.MANUFACTURER} ${Build.MODEL}".trim()
    ): Result<String> = withContext(Dispatchers.IO) {
        val cleanPin = pin.trim().uppercase()
        if (cleanPin.isEmpty()) {
            return@withContext Result.failure(IllegalArgumentException("Inserisci il codice PIN mostrato su Octavia PC."))
        }

        val payload = JSONObject().apply {
            put("pin", cleanPin)
            put("device_name", deviceName)
        }.toString()

        val candidates = listOf("${server.baseUrl}/api/auth/pair", "${server.baseUrl}/login")
        var lastError = "Pairing fallito."

        for (url in candidates) {
            try {
                val request = Request.Builder()
                    .url(url)
                    .post(payload.toRequestBody(JSON_MEDIA_TYPE))
                    .build()

                httpClient.newCall(request).execute().use { response ->
                    val rawBody = response.body?.string().orEmpty()
                    if (response.isSuccessful) {
                        val json = JSONObject(rawBody)
                        val token = json.optString("device_token").ifBlank { json.optString("token") }
                        if (token.isNotBlank()) {
                            saveDeviceToken(token)
                            if (!server.isRemote) {
                                saveLastServer(server)
                            }
                            return@withContext Result.success(token)
                        }
                        lastError = "Token non presente nella risposta del server."
                    } else if (response.code == 404) {
                        lastError = "Endpoint $url non disponibile (404)."
                    } else {
                        val errMsg = runCatching { JSONObject(rawBody).optString("error") }.getOrNull()
                        return@withContext Result.failure(
                            IllegalStateException(errMsg?.takeIf { it.isNotBlank() } ?: "PIN non valido o scaduto (HTTP ${response.code}).")
                        )
                    }
                }
            } catch (exc: Exception) {
                lastError = exc.message ?: "Errore di connessione verso ${server.host}:${server.port}"
            }
        }

        Result.failure(IllegalStateException(lastError))
    }

    /**
     * OkHttpClient con gestione sicura del certificato self-signed di Octavia:
     * - Valida normalmente i certificati CA per Internet pubblico.
     * - Accetta il certificato self-signed di Octavia (CN/O Octavia o SAN locale/Tailscale)
     *   anche quando l'host nella URL è un IP Tailscale (`100.64.0.0/10`), MagicDNS (`*.ts.net`),
     *   LAN privata (RFC1918) o l'host esplicito salvato in `tailscaleUrl`.
     */
    private fun buildLanAndTailscaleOkHttpClient(): OkHttpClient {
        val systemTrustManager = defaultSystemTrustManager()
        val octaviaTrustManager = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                systemTrustManager.checkClientTrusted(chain, authType)
            }

            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                if (chain.isNullOrEmpty()) {
                    throw IllegalArgumentException("Catena certificati vuota.")
                }
                try {
                    systemTrustManager.checkServerTrusted(chain, authType)
                } catch (standardErr: Exception) {
                    val leaf = chain[0]
                    leaf.checkValidity()
                    if (!isOctaviaSelfSignedCert(leaf)) {
                        throw standardErr
                    }
                }
            }

            override fun getAcceptedIssuers(): Array<X509Certificate> = systemTrustManager.acceptedIssuers
        }

        val sslContext = SSLContext.getInstance("TLS").apply {
            init(null, arrayOf(octaviaTrustManager), SecureRandom())
        }

        val tailscaleAwareHostnameVerifier = HostnameVerifier { hostname, session ->
            val configuredRemoteHost = getTailscaleServer()?.host
            if (isPrivateOrTailscaleHost(hostname) ||
                (!configuredRemoteHost.isNullOrBlank() && hostname.equals(configuredRemoteHost, ignoreCase = true))
            ) {
                true
            } else {
                javax.net.ssl.HttpsURLConnection.getDefaultHostnameVerifier().verify(hostname, session)
            }
        }

        return OkHttpClient.Builder()
            .sslSocketFactory(sslContext.socketFactory, octaviaTrustManager)
            .hostnameVerifier(tailscaleAwareHostnameVerifier)
            .connectTimeout(5, TimeUnit.SECONDS)
            .readTimeout(10, TimeUnit.SECONDS)
            .writeTimeout(10, TimeUnit.SECONDS)
            .build()
    }

    private fun defaultSystemTrustManager(): X509TrustManager {
        val factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        factory.init(null as KeyStore?)
        return factory.trustManagers.filterIsInstance<X509TrustManager>().first()
    }

    private fun isOctaviaSelfSignedCert(cert: X509Certificate): Boolean {
        val subject = cert.subjectX500Principal?.name.orEmpty().lowercase()
        val issuer = cert.issuerX500Principal?.name.orEmpty().lowercase()
        if (subject.contains("octavia") || issuer.contains("octavia") || subject.contains("localhost")) {
            return true
        }
        val sans = runCatching { cert.subjectAlternativeNames }.getOrNull().orEmpty()
        return sans.any { entry ->
            val value = entry.getOrNull(1)?.toString().orEmpty()
            isPrivateOrTailscaleHost(value)
        }
    }

    companion object {
        private const val PREFS_NAME = "octavia_remote_secure_prefs"
        private const val KEY_DEVICE_TOKEN = "device_token"
        private const val KEY_CONNECTION_MODE = "connection_mode"
        private const val KEY_LAST_NAME = "last_server_name"
        private const val KEY_LAST_HOST = "last_server_host"
        private const val KEY_LAST_PORT = "last_server_port"
        private const val KEY_LAST_HTTPS = "last_server_https"
        private const val KEY_LAST_WIFI_SSID = "last_wifi_ssid"
        private const val KEY_TAILSCALE_URL = "tailscale_url"
        private const val KEY_LEGACY_REMOTE_URL = "remote_host_url"
        private const val KEY_CHAT_VISIBLE = "chat_visible"
        private const val KEY_NOTIF_COLLAPSED = "notifications_collapsed"
        private const val KEY_PILOT_ENABLED = "pilot_enabled"
        private const val DEFAULT_PORT = 8000
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

        fun isPrivateOrTailscaleHost(host: String?): Boolean {
            val clean = host?.trim()?.lowercase().orEmpty()
            if (clean.isEmpty()) return false
            if (clean == "localhost" || clean.endsWith(".local") || clean.endsWith(".ts.net")) return true
            return runCatching {
                val addr = InetAddress.getByName(clean)
                if (addr.isSiteLocalAddress || addr.isLoopbackAddress || addr.isLinkLocalAddress) {
                    return true
                }
                if (addr is Inet4Address) {
                    val b = addr.address
                    val first = b[0].toInt() and 0xFF
                    val second = b[1].toInt() and 0xFF
                    // Range Tailscale CGNAT 100.64.0.0/10 (100.64.0.0 - 100.127.255.255)
                    if (first == 100 && second in 64..127) {
                        return true
                    }
                }
                false
            }.getOrDefault(false)
        }
    }
}
