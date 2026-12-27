package com.octavia.remote.pilot

import java.util.concurrent.ConcurrentHashMap

data class LessonEntry(
    val failures: Int,
    val lastReason: String,
    val lastTimestampMs: Long
)

/**
 * Memoria leggera ispirata a Lessons.kt di OpenUltron.
 * Registra le azioni fallite su una determinata app per evitare loop ripetitivi.
 */
object PilotLessons {

    private const val MAX_FAILURES_BEFORE_SKIP = 3
    private const val COOLDOWN_MS = 5 * 60 * 1000L // 5 minuti

    private val entries = ConcurrentHashMap<String, LessonEntry>()

    private fun key(packageName: String?, actionType: String, targetText: String): String {
        return "${packageName.orEmpty().lowercase()}|$actionType|${targetText.trim().lowercase()}"
    }

    fun shouldSkip(packageName: String?, actionType: String, targetText: String = ""): Boolean {
        val k = key(packageName, actionType, targetText)
        val entry = entries[k] ?: return false
        val expired = (System.currentTimeMillis() - entry.lastTimestampMs) > COOLDOWN_MS
        if (expired) {
            entries.remove(k)
            return false
        }
        return entry.failures >= MAX_FAILURES_BEFORE_SKIP
    }

    fun recordFailure(packageName: String?, actionType: String, targetText: String = "", reason: String = "failed") {
        val k = key(packageName, actionType, targetText)
        val now = System.currentTimeMillis()
        entries.compute(k) { _, existing ->
            if (existing == null || (now - existing.lastTimestampMs) > COOLDOWN_MS) {
                LessonEntry(failures = 1, lastReason = reason, lastTimestampMs = now)
            } else {
                LessonEntry(
                    failures = existing.failures + 1,
                    lastReason = reason,
                    lastTimestampMs = now
                )
            }
        }
    }

    fun recordSuccess(packageName: String?, actionType: String, targetText: String = "") {
        entries.remove(key(packageName, actionType, targetText))
    }

    fun clear() {
        entries.clear()
    }
}
