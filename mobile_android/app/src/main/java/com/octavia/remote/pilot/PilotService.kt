package com.octavia.remote.pilot

import android.accessibilityservice.AccessibilityService
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo

data class PilotActionOutcome(
    val ok: Boolean,
    val output: String,
    val decision: PilotDecision = PilotDecision.ALLOW,
    val packageName: String = ""
)

class PilotService : AccessibilityService() {

    @Volatile
    private var lastPackageName: String = ""

    companion object {
        private const val TAG = "OctaviaPilot"

        @Volatile
        var instance: PilotService? = null
            private set

        val isEnabled: Boolean
            get() = instance != null
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Non facciamo nulla di invasivo in background: memorizziamo solo il packageName attivo.
        val pkg = event?.packageName?.toString()?.trim()
        if (!pkg.isNullOrEmpty()) {
            lastPackageName = pkg
        }
    }

    override fun onInterrupt() {
        instance = null
    }

    override fun onDestroy() {
        super.onDestroy()
        instance = null
    }

    /** Restituisce il packageName dell'app attualmente in primo piano. */
    fun getCurrentPackageName(): String {
        val fromRoot = rootInActiveWindow?.packageName?.toString()?.trim()
        return if (!fromRoot.isNullOrEmpty()) fromRoot else lastPackageName
    }

    /** Legge tutti i testi visibili attualmente sullo schermo (escludendo i campi password). */
    fun readScreenTexts(maxItems: Int = 80): List<String> {
        val root = rootInActiveWindow ?: return emptyList()
        val result = mutableListOf<String>()
        collectTexts(root, result, maxItems)
        return result
    }

    private fun collectTexts(node: AccessibilityNodeInfo?, out: MutableList<String>, maxItems: Int) {
        if (node == null || out.size >= maxItems) return
        if (!node.isPassword) {
            val text = node.text?.toString()?.trim()
            val desc = node.contentDescription?.toString()?.trim()
            if (!text.isNullOrEmpty()) out.add(text)
            else if (!desc.isNullOrEmpty()) out.add(desc)
        }

        for (i in 0 until node.childCount) {
            if (out.size >= maxItems) break
            collectTexts(node.getChild(i), out, maxItems)
        }
    }

    /** Cerca un elemento che contiene il testo indicato e prova a cliccarlo, filtrato da PilotRules e PilotLessons. */
    fun clickByText(targetText: String, bypassConfirm: Boolean = false): Boolean {
        val pkg = rootInActiveWindow?.packageName?.toString()?.takeIf { it.isNotBlank() } ?: lastPackageName
        val rule = PilotRules.evaluate(pkg, "click_text", targetText)
        if (rule.decision == PilotDecision.DENY) {
            Log.w(TAG, "Click negato su '$targetText' (pkg=$pkg): ${rule.reason}")
            return false
        }
        if (rule.decision == PilotDecision.REQUIRE_CONFIRM && !bypassConfirm) {
            Log.w(TAG, "Click bloccato in attesa conferma su '$targetText' (pkg=$pkg): ${rule.reason}")
            return false
        }
        if (PilotLessons.shouldSkip(pkg, "click_text", targetText)) {
            Log.w(TAG, "Click saltato per troppi fallimenti recenti su '$targetText' (pkg=$pkg)")
            return false
        }

        val ok = performClickByText(targetText)
        if (ok) {
            PilotLessons.recordSuccess(pkg, "click_text", targetText)
        } else {
            PilotLessons.recordFailure(pkg, "click_text", targetText, "Elemento '$targetText' non trovato")
        }
        return ok
    }

    private fun performClickByText(targetText: String): Boolean {
        val root = rootInActiveWindow ?: return false
        val matches = root.findAccessibilityNodeInfosByText(targetText)
        for (node in matches) {
            var current: AccessibilityNodeInfo? = node
            while (current != null) {
                if (current.isClickable) {
                    return current.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                }
                current = current.parent
            }
        }
        return false
    }

    /** Scorre verso il basso il primo contenitore scrollabile visibile. */
    fun scrollDown(): Boolean {
        val root = rootInActiveWindow ?: return false
        return scrollNode(root, AccessibilityNodeInfo.ACTION_SCROLL_FORWARD)
    }

    /** Scorre verso l'alto il primo contenitore scrollabile visibile. */
    fun scrollUp(): Boolean {
        val root = rootInActiveWindow ?: return false
        return scrollNode(root, AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD)
    }

    private fun scrollNode(node: AccessibilityNodeInfo?, action: Int): Boolean {
        if (node == null) return false
        if (node.isScrollable) {
            return node.performAction(action)
        }
        for (i in 0 until node.childCount) {
            if (scrollNode(node.getChild(i), action)) return true
        }
        return false
    }

    /** Azioni globali sicure: Home e Indietro. */
    fun goHome(): Boolean = performGlobalAction(GLOBAL_ACTION_HOME)
    fun goBack(): Boolean = performGlobalAction(GLOBAL_ACTION_BACK)

    /** Dispatcher rapido retrocompatibile per azioni ricevute via WebSocket da Octavia PC. */
    fun executeAction(action: String, target: String = ""): Pair<Boolean, String> {
        val outcome = executeActionDetailed(action, target)
        return outcome.ok to outcome.output
    }

    /** Dispatcher completo con controllo PilotRules (ALLOW/REQUIRE_CONFIRM/DENY) e PilotLessons. */
    fun executeActionDetailed(
        action: String,
        target: String = "",
        bypassConfirm: Boolean = false
    ): PilotActionOutcome {
        val normalizedAction = action.trim().lowercase()
        val pkg = getCurrentPackageName()

        val rule = PilotRules.evaluate(pkg, normalizedAction, target)
        if (rule.decision == PilotDecision.DENY) {
            Log.w(TAG, "Azione '$normalizedAction' negata (pkg=$pkg): ${rule.reason}")
            return PilotActionOutcome(
                ok = false,
                output = rule.reason,
                decision = PilotDecision.DENY,
                packageName = pkg
            )
        }
        if (rule.decision == PilotDecision.REQUIRE_CONFIRM && !bypassConfirm) {
            Log.w(TAG, "Azione '$normalizedAction' richiede conferma (pkg=$pkg): ${rule.reason}")
            return PilotActionOutcome(
                ok = false,
                output = rule.reason,
                decision = PilotDecision.REQUIRE_CONFIRM,
                packageName = pkg
            )
        }

        if (normalizedAction != "read_screen" && PilotLessons.shouldSkip(pkg, normalizedAction, target)) {
            Log.w(TAG, "Azione '$normalizedAction' su '$target' saltata da PilotLessons (pkg=$pkg)")
            return PilotActionOutcome(
                ok = false,
                output = "Azione '$normalizedAction' saltata temporaneamente (troppi fallimenti recenti su '$target').",
                decision = PilotDecision.ALLOW,
                packageName = pkg
            )
        }

        val (ok, output) = when (normalizedAction) {
            "click_text" -> {
                if (target.isBlank()) false to "Testo target vuoto"
                else {
                    val clicked = performClickByText(target)
                    clicked to if (clicked) "Click su '$target' eseguito." else "Elemento '$target' non trovato."
                }
            }
            "scroll_down" -> {
                val scrolled = scrollDown()
                scrolled to if (scrolled) "Scorrimento verso il basso eseguito." else "Nessun contenitore scrollabile."
            }
            "scroll_up" -> {
                val scrolled = scrollUp()
                scrolled to if (scrolled) "Scorrimento verso l'alto eseguito." else "Nessun contenitore scrollabile."
            }
            "go_home" -> {
                val done = goHome()
                done to if (done) "Tornato alla schermata Home." else "Azione Home non riuscita."
            }
            "go_back" -> {
                val done = goBack()
                done to if (done) "Azione Indietro eseguita." else "Azione Indietro non riuscita."
            }
            "read_screen" -> {
                val texts = readScreenTexts()
                true to texts.joinToString("\n")
            }
            else -> false to "Azione Pilot non supportata: $action"
        }

        if (normalizedAction != "read_screen") {
            if (ok) {
                PilotLessons.recordSuccess(pkg, normalizedAction, target)
            } else {
                PilotLessons.recordFailure(pkg, normalizedAction, target, output)
            }
        }

        return PilotActionOutcome(
            ok = ok,
            output = output,
            decision = PilotDecision.ALLOW,
            packageName = pkg
        )
    }
}
