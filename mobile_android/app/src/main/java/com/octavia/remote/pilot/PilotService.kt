package com.octavia.remote.pilot

import android.accessibilityservice.AccessibilityService
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo

class PilotService : AccessibilityService() {

    companion object {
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
        // Non facciamo nulla di invasivo in background: agiamo solo su comando esplicito.
    }

    override fun onInterrupt() {
        instance = null
    }

    override fun onDestroy() {
        super.onDestroy()
        instance = null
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

    /** Cerca un elemento che contiene il testo indicato e prova a cliccarlo. */
    fun clickByText(targetText: String): Boolean {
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

    /** Dispatcher rapido per azioni ricevute via WebSocket da Octavia PC. */
    fun executeAction(action: String, target: String = ""): Pair<Boolean, String> {
        return when (action.trim().lowercase()) {
            "click_text" -> {
                if (target.isBlank()) false to "Testo target vuoto"
                else {
                    val ok = clickByText(target)
                    ok to if (ok) "Click su '$target' eseguito." else "Elemento '$target' non trovato."
                }
            }
            "scroll_down" -> {
                val ok = scrollDown()
                ok to if (ok) "Scorrimento verso il basso eseguito." else "Nessun contenitore scrollabile."
            }
            "scroll_up" -> {
                val ok = scrollUp()
                ok to if (ok) "Scorrimento verso l'alto eseguito." else "Nessun contenitore scrollabile."
            }
            "go_home" -> {
                val ok = goHome()
                ok to if (ok) "Tornato alla schermata Home." else "Azione Home non riuscita."
            }
            "go_back" -> {
                val ok = goBack()
                ok to if (ok) "Azione Indietro eseguita." else "Azione Indietro non riuscita."
            }
            "read_screen" -> {
                val texts = readScreenTexts()
                true to texts.joinToString("\n")
            }
            else -> false to "Azione Pilot non supportata: $action"
        }
    }
}
