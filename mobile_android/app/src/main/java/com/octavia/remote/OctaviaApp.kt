package com.octavia.remote

import android.app.Application
import com.octavia.remote.auth.AuthRepository
import com.octavia.remote.discovery.OctaviaDiscoveryManager
import com.octavia.remote.network.OctaviaApiClient

class OctaviaApp : Application() {

    lateinit var authRepository: AuthRepository
        private set

    lateinit var apiClient: OctaviaApiClient
        private set

    lateinit var discoveryManager: OctaviaDiscoveryManager
        private set

    override fun onCreate() {
        super.onCreate()
        authRepository = AuthRepository(this)
        apiClient = OctaviaApiClient(authRepository)
        discoveryManager = OctaviaDiscoveryManager(this, authRepository, apiClient)
    }
}
