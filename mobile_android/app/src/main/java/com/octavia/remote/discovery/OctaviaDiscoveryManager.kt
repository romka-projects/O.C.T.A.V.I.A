package com.octavia.remote.discovery

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.util.Log
import com.octavia.remote.auth.AuthRepository
import com.octavia.remote.network.ConnectionMode
import com.octavia.remote.network.DiscoveredServer
import com.octavia.remote.network.HealthCheckResult
import com.octavia.remote.network.OctaviaApiClient
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import java.net.Inet4Address
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

sealed interface DiscoveryState {
    data class Searching(val detail: String = "Ricerca PC nella rete...") : DiscoveryState
    data class Connected(val server: DiscoveredServer, val latencyMs: Long? = null) : DiscoveryState
    data class Unreachable(val message: String) : DiscoveryState
}

/**
 * Motore di connessione ibrida Smart Failover per Octavia Remote:
 * - Step 1 (LAN): scansione NSD `_octavia._tcp.` + ping rapido ultimo IP LAN con timeout 3s.
 * - Step 2 (Fallback Tailscale): health-check (`GET /api/health` / `/api/telemetry`, timeout 4s) verso `tailscaleUrl`.
 * - Step 3 (Cambio rete): `ConnectivityManager.NetworkCallback` riesegue automaticamente la selezione
 *   al passaggio Wi-Fi <-> 4G/5G senza riavvii manuali.
 */
class OctaviaDiscoveryManager(
    context: Context,
    private val authRepository: AuthRepository,
    private val apiClient: OctaviaApiClient
) {
    private val appContext = context.applicationContext
    private val nsdManager = appContext.getSystemService(Context.NSD_SERVICE) as NsdManager
    private val wifiManager = appContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
    private val connectivityManager =
        appContext.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val resolveExecutor = Executors.newSingleThreadExecutor()

    private val _state = MutableStateFlow<DiscoveryState>(DiscoveryState.Searching())
    val state: StateFlow<DiscoveryState> = _state.asStateFlow()

    private val started = AtomicBoolean(false)
    private val nsdActive = AtomicBoolean(false)
    private var evaluationJob: Job? = null
    private var networkChangeDebounceJob: Job? = null
    private var pendingLocalDeferred: CompletableDeferred<DiscoveredServer>? = null

    private var multicastLock: WifiManager.MulticastLock? = null
    private var discoveryListener: NsdManager.DiscoveryListener? = null
    private var serviceInfoCallback: Any? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null
    private var lastTransportSignature: String? = null

    fun startDiscovery() {
        if (!started.compareAndSet(false, true)) return
        registerNetworkCallback()
        triggerEvaluation(reason = "avvio")
    }

    fun stopDiscovery() {
        if (!started.compareAndSet(true, false)) return
        unregisterNetworkCallback()
        networkChangeDebounceJob?.cancel()
        evaluationJob?.cancel()
        stopNsdInternal()
    }

    fun restartDiscovery() {
        if (!started.get()) {
            startDiscovery()
            return
        }
        triggerEvaluation(reason = "riconnessione manuale")
    }

    /**
     * Esegue immediatamente la pipeline di connessione attiva e restituisce l'esito
     * con latenza misurata in millisecondi (per il pulsante "Testa e Riconnetti").
     */
    suspend fun testAndReconnect(): HealthCheckResult {
        evaluationJob?.cancel()
        stopNsdInternal()
        return runFailoverPipeline()
    }

    private fun triggerEvaluation(reason: String) {
        Log.i(TAG, "Valutazione canale connessione ($reason)...")
        evaluationJob?.cancel()
        evaluationJob = scope.launch {
            runFailoverPipeline()
        }
    }

    private suspend fun runFailoverPipeline(): HealthCheckResult {
        val mode = authRepository.getConnectionMode()
        val tailscaleServer = authRepository.getTailscaleServer()

        // Modalità SOLO REMOTO
        if (mode == ConnectionMode.REMOTE_ONLY) {
            stopNsdInternal()
            if (tailscaleServer == null) {
                val msg = "Inserisci l'URL Tailscale nelle impostazioni."
                _state.value = DiscoveryState.Unreachable(msg)
                return HealthCheckResult(reachable = false, latencyMs = 0L, isRemote = true, detail = msg)
            }
            _state.value = DiscoveryState.Searching("Verifica Tailscale (${tailscaleServer.host})...")
            val check = apiClient.checkHealth(tailscaleServer, timeoutMs = REMOTE_HEALTH_TIMEOUT_MS)
            if (check.reachable) {
                _state.value = DiscoveryState.Connected(tailscaleServer, latencyMs = check.latencyMs)
            } else {
                _state.value = DiscoveryState.Unreachable("Remoto Tailscale non raggiungibile (${check.detail})")
            }
            return check
        }

        // Step 1: Tentativo LAN (NSD + ping ultimo IP locale se siamo su Wi-Fi) con timeout 3 secondi
        val wifiConnected = isWifiTransportActive()
        if (wifiConnected || mode == ConnectionMode.LOCAL_ONLY) {
            _state.value = DiscoveryState.Searching("Ricerca LAN locale (_octavia._tcp.)...")
            val localAttempt = discoverLocalWithTimeout(NSD_TIMEOUT_MS)
            if (localAttempt != null) {
                val (localServer, latencyMs) = localAttempt
                authRepository.saveLastServer(localServer)
                _state.value = DiscoveryState.Connected(localServer, latencyMs = latencyMs)
                return HealthCheckResult(
                    reachable = true,
                    latencyMs = latencyMs,
                    isRemote = false,
                    detail = "LAN Locale (${localServer.host}:${localServer.port})"
                )
            }
        }

        // Modalità SOLO LOCALE -> non eseguire fallback Tailscale
        if (mode == ConnectionMode.LOCAL_ONLY) {
            val msg = "Nessun Octavia PC trovato sulla LAN locale."
            _state.value = DiscoveryState.Unreachable(msg)
            return HealthCheckResult(reachable = false, latencyMs = NSD_TIMEOUT_MS, isRemote = false, detail = msg)
        }

        // Step 2 (AUTO): Fallback automatico verso URL Tailscale con health-check (timeout 4 secondi)
        if (tailscaleServer != null) {
            _state.value = DiscoveryState.Searching("Fallback Tailscale (${tailscaleServer.host})...")
            val remoteCheck = apiClient.checkHealth(tailscaleServer, timeoutMs = REMOTE_HEALTH_TIMEOUT_MS)
            if (remoteCheck.reachable) {
                _state.value = DiscoveryState.Connected(tailscaleServer, latencyMs = remoteCheck.latencyMs)
                return remoteCheck
            }
            val msg = "LAN assente e Tailscale non raggiungibile (${remoteCheck.detail})"
            _state.value = DiscoveryState.Unreachable(msg)
            return remoteCheck.copy(detail = msg)
        }

        val noRemoteMsg = if (wifiConnected) {
            "PC non trovato in LAN. Configura l'URL Tailscale per l'accesso remoto."
        } else {
            "Sei su rete mobile senza URL Tailscale configurato."
        }
        _state.value = DiscoveryState.Unreachable(noRemoteMsg)
        return HealthCheckResult(reachable = false, latencyMs = NSD_TIMEOUT_MS, isRemote = false, detail = noRemoteMsg)
    }

    /**
     * Step 1: avvia NSD `_octavia._tcp.` e in parallelo un ping rapido all'ultimo IP locale conosciuto.
     * Il primo che risponde in modo valido vince entro `timeoutMs` (3s).
     */
    private suspend fun discoverLocalWithTimeout(timeoutMs: Long): Pair<DiscoveredServer, Long>? {
        val foundDeferred = CompletableDeferred<DiscoveredServer>()
        pendingLocalDeferred = foundDeferred

        stopNsdInternal()
        startNsdInternal()

        // Ping parallelo dell'ultimo server LAN salvato (veloce se siamo sullo stesso Wi-Fi)
        val cachedLan = authRepository.getLastServer()
        val cachedProbeJob = if (cachedLan != null) {
            scope.launch {
                val res = apiClient.checkHealth(cachedLan, timeoutMs = minOf(1800L, timeoutMs))
                if (res.reachable && !foundDeferred.isCompleted) {
                    foundDeferred.complete(cachedLan)
                }
            }
        } else {
            null
        }

        val resolved = try {
            withTimeoutOrNull(timeoutMs) { foundDeferred.await() }
        } finally {
            cachedProbeJob?.cancel()
            pendingLocalDeferred = null
        }

        if (resolved == null) {
            stopNsdInternal()
            return null
        }

        // Misura la latenza effettiva del server locale appena confermato
        val health = apiClient.checkHealth(resolved, timeoutMs = 2000L)
        return if (health.reachable) {
            resolved to health.latencyMs
        } else {
            stopNsdInternal()
            null
        }
    }

    // ── Step 3: ConnectivityManager.NetworkCallback (Wi-Fi <-> 4G/5G) ───────

    private fun registerNetworkCallback() {
        val cm = connectivityManager ?: return
        if (networkCallback != null) return

        var lastNetworkHandle: Long? = cm.activeNetwork?.networkHandle
        lastTransportSignature = currentTransportSignature()
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                val handle = network.networkHandle
                if (handle == lastNetworkHandle) return
                lastNetworkHandle = handle
                scheduleNetworkReevaluation("rete disponibile")
            }

            override fun onLost(network: Network) {
                if (network.networkHandle == lastNetworkHandle) {
                    lastNetworkHandle = null
                }
                scheduleNetworkReevaluation("rete persa")
            }

            override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
                val sig = buildTransportSignature(caps)
                if (sig != lastTransportSignature) {
                    lastTransportSignature = sig
                    scheduleNetworkReevaluation("cambio trasporto -> $sig")
                }
            }
        }
        networkCallback = cb
        runCatching { cm.registerDefaultNetworkCallback(cb) }
            .onFailure { Log.w(TAG, "registerDefaultNetworkCallback fallito", it) }
    }

    private fun unregisterNetworkCallback() {
        val cm = connectivityManager ?: return
        networkCallback?.let { cb ->
            runCatching { cm.unregisterNetworkCallback(cb) }
        }
        networkCallback = null
    }

    private fun scheduleNetworkReevaluation(reason: String) {
        if (!started.get()) return
        networkChangeDebounceJob?.cancel()
        networkChangeDebounceJob = scope.launch {
            delay(NETWORK_SWITCH_DEBOUNCE_MS)
            if (started.get()) {
                triggerEvaluation(reason)
            }
        }
    }

    private fun isWifiTransportActive(): Boolean {
        val cm = connectivityManager ?: return true
        val activeNet = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(activeNet) ?: return false
        return caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
    }

    private fun currentTransportSignature(): String {
        val cm = connectivityManager ?: return "unknown"
        val caps = cm.activeNetwork?.let { cm.getNetworkCapabilities(it) } ?: return "none"
        return buildTransportSignature(caps)
    }

    private fun buildTransportSignature(caps: NetworkCapabilities): String {
        val wifi = caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
        val cell = caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)
        val vpn = caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
        return "wifi=$wifi|cell=$cell|vpn=$vpn"
    }

    // ── NSD interno (`_octavia._tcp.`) ──────────────────────────────────────

    private fun startNsdInternal() {
        if (!nsdActive.compareAndSet(false, true)) return
        acquireMulticastLock()

        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(regType: String) {
                Log.d(TAG, "NSD avviato per $regType")
            }

            override fun onServiceFound(serviceInfo: NsdServiceInfo) {
                val type = serviceInfo.serviceType.orEmpty()
                if (!type.contains(SERVICE_TYPE_SHORT, ignoreCase = true)) return
                resolveNsdService(serviceInfo)
            }

            override fun onServiceLost(serviceInfo: NsdServiceInfo) {
                val current = _state.value
                if (current is DiscoveryState.Connected &&
                    !current.server.isRemote &&
                    current.server.serviceName.equals(serviceInfo.serviceName, ignoreCase = true)
                ) {
                    scheduleNetworkReevaluation("servizio LAN perso")
                }
            }

            override fun onDiscoveryStopped(serviceType: String) = Unit

            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
                Log.w(TAG, "NSD start failed ($errorCode)")
                nsdActive.set(false)
                releaseMulticastLock()
            }

            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) = Unit
        }

        discoveryListener = listener
        runCatching {
            nsdManager.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, listener)
        }.onFailure {
            nsdActive.set(false)
            releaseMulticastLock()
        }
    }

    private fun stopNsdInternal() {
        if (!nsdActive.compareAndSet(true, false)) return
        unregisterServiceCallbackIfAny()
        discoveryListener?.let { listener ->
            runCatching { nsdManager.stopServiceDiscovery(listener) }
        }
        discoveryListener = null
        releaseMulticastLock()
    }

    private fun resolveNsdService(serviceInfo: NsdServiceInfo) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            unregisterServiceCallbackIfAny()
            val callback = object : NsdManager.ServiceInfoCallback {
                override fun onServiceInfoCallbackRegistrationFailed(errorCode: Int) = Unit

                override fun onServiceUpdated(info: NsdServiceInfo) {
                    val address = info.hostAddresses
                        .firstOrNull { it is Inet4Address && !it.isLoopbackAddress }
                        ?: info.hostAddresses.firstOrNull()
                    val host = address?.hostAddress ?: return
                    onLocalResolved(info, host, info.port)
                }

                override fun onServiceLost() = Unit
                override fun onServiceInfoCallbackUnregistered() = Unit
            }
            serviceInfoCallback = callback
            runCatching { nsdManager.registerServiceInfoCallback(serviceInfo, resolveExecutor, callback) }
        } else {
            resolveExecutor.execute {
                @Suppress("DEPRECATION")
                nsdManager.resolveService(serviceInfo, object : NsdManager.ResolveListener {
                    override fun onResolveFailed(info: NsdServiceInfo, errorCode: Int) = Unit

                    override fun onServiceResolved(info: NsdServiceInfo) {
                        @Suppress("DEPRECATION")
                        val host = info.host?.hostAddress ?: return
                        onLocalResolved(info, host, info.port)
                    }
                })
            }
        }
    }

    private fun onLocalResolved(info: NsdServiceInfo, host: String, port: Int) {
        val protoAttr = info.attributes["proto"]?.toString(Charsets.UTF_8)?.lowercase()
        val useHttps = protoAttr == "https"
        val resolved = DiscoveredServer(
            serviceName = info.serviceName.ifBlank { "Octavia PC" },
            host = host,
            port = port,
            useHttps = useHttps,
            isRemote = false
        )
        authRepository.saveLastServer(resolved)
        pendingLocalDeferred?.complete(resolved)
        // Se eravamo già in modalità remota (AUTO) e rientriamo su Wi-Fi locale, aggiorna subito a LAN
        val cur = _state.value
        if (authRepository.getConnectionMode() == ConnectionMode.AUTO &&
            cur is DiscoveryState.Connected && cur.server.isRemote
        ) {
            _state.value = DiscoveryState.Connected(resolved)
        }
    }

    private fun unregisterServiceCallbackIfAny() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            (serviceInfoCallback as? NsdManager.ServiceInfoCallback)?.let { cb ->
                runCatching { nsdManager.unregisterServiceInfoCallback(cb) }
            }
            serviceInfoCallback = null
        }
    }

    private fun acquireMulticastLock() {
        runCatching {
            if (multicastLock == null) {
                multicastLock = wifiManager?.createMulticastLock("OctaviaNsdLock")?.apply {
                    setReferenceCounted(false)
                }
            }
            multicastLock?.acquire()
        }
    }

    private fun releaseMulticastLock() {
        runCatching {
            if (multicastLock?.isHeld == true) {
                multicastLock?.release()
            }
        }
    }

    companion object {
        private const val TAG = "OctaviaDiscovery"
        const val SERVICE_TYPE = "_octavia._tcp."
        private const val SERVICE_TYPE_SHORT = "_octavia._tcp"
        const val NSD_TIMEOUT_MS = 3000L
        const val REMOTE_HEALTH_TIMEOUT_MS = 4000L
        private const val NETWORK_SWITCH_DEBOUNCE_MS = 650L
    }
}
