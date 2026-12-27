package com.octavia.remote.tile

import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.widget.Toast
import com.octavia.remote.OctaviaApp
import com.octavia.remote.discovery.DiscoveryState
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Quick Settings Tile nativo di Android:
 * permette di attivare/disattivare Z.O.N.E. / Protocollo Studio con un solo tap dalla
 * tendina delle impostazioni rapide senza aprire Octavia Remote.
 */
class OctaviaQuickTileService : TileService() {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onStartListening() {
        super.onStartListening()
        refreshTileState()
    }

    override fun onClick() {
        super.onClick()
        val app = application as OctaviaApp
        val server = (app.discoveryManager.state.value as? DiscoveryState.Connected)?.server
            ?: app.authRepository.getRemoteServer()
            ?: app.authRepository.getLastServer()

        if (server == null || !app.authRepository.hasDeviceToken()) {
            showToast("Apri Octavia Remote per completare il pairing Wi-Fi.")
            updateTile(active = false, subtitle = "Non associato")
            return
        }

        val tile = qsTile ?: return
        val currentlyActive = tile.state == Tile.STATE_ACTIVE

        serviceScope.launch {
            if (currentlyActive) {
                // Disattiva Z.O.N.E. e richiama Protocollo Standby solo se Z.O.N.E. risponde
                val res = app.apiClient.controlZone(server, action = "reset")
                if (res.isSuccess) {
                    app.apiClient.sendRemoteCommand(server, "Attiva Protocollo Standby", mode = "command")
                    updateTile(active = false, subtitle = "Standby")
                    showToast("Z.O.N.E. fermato · Standby attivo")
                } else {
                    showToast("Octavia PC non raggiungibile.")
                }
            } else {
                // Avvia Z.O.N.E. 50 min e Protocollo Studio solo se Z.O.N.E. risponde
                val zoneRes = app.apiClient.controlZone(server, action = "start", mode = "intense", durationMinutes = 50)
                if (zoneRes.isSuccess) {
                    app.apiClient.sendRemoteCommand(server, "Attiva Protocollo Studio", mode = "command")
                    updateTile(active = true, subtitle = "Studio 50m")
                    showToast("Protocollo Studio & Z.O.N.E. attivati")
                } else {
                    showToast("Octavia PC non raggiungibile.")
                }
            }
        }
    }

    private fun refreshTileState() {
        val app = application as OctaviaApp
        val server = (app.discoveryManager.state.value as? DiscoveryState.Connected)?.server
            ?: app.authRepository.getRemoteServer()
            ?: app.authRepository.getLastServer()

        if (server == null || !app.authRepository.hasDeviceToken()) {
            updateTile(active = false, subtitle = "Non associato")
            return
        }

        serviceScope.launch {
            app.apiClient.getZoneState(server).fold(
                onSuccess = { zone ->
                    val sub = if (zone.isActive) "FOCUS ${zone.formattedRemaining}" else "Pronto"
                    updateTile(active = zone.isActive, subtitle = sub)
                },
                onFailure = {
                    updateTile(active = false, subtitle = "Offline")
                }
            )
        }
    }

    private fun updateTile(active: Boolean, subtitle: String) {
        serviceScope.launch(Dispatchers.Main) {
            val tile = qsTile ?: return@launch
            tile.state = if (active) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
            tile.label = "Octavia Z.O.N.E."
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                tile.subtitle = subtitle
            }
            tile.updateTile()
        }
    }

    private fun showToast(message: String) {
        serviceScope.launch {
            withContext(Dispatchers.Main) {
                Toast.makeText(applicationContext, message, Toast.LENGTH_SHORT).show()
            }
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        serviceScope.cancel()
    }
}
