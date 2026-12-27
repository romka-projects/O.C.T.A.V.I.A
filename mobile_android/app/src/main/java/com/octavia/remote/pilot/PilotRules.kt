package com.octavia.remote.pilot

enum class PilotDecision {
    ALLOW,
    REQUIRE_CONFIRM,
    DENY
}

data class PilotRuleResult(
    val decision: PilotDecision,
    val reason: String
)

/**
 * Regole di sicurezza ispirate a PilotRules.kt di OpenUltron.
 * Impedisce azioni automatiche su app sensibili o testi critici.
 */
object PilotRules {

    // App bloccate del tutto (banca, password manager, autenticazione, impostazioni di sicurezza)
    private val blockedPackageKeywords = listOf(
        "bank", "banca", "revolut", "paypal", "satispay", "postepay", "intesa", "unicredit",
        "bitwarden", "1password", "keepass", "authenticator", "authy",
        "com.android.settings", "permissioncontroller"
    )

    // Testi di pulsanti che richiedono sempre conferma esplicita prima del click
    private val confirmActionKeywords = listOf(
        "paga", "pay", "acquista", "buy", "ordina", "order",
        "elimina", "delete", "cancella", "rimuovi", "remove", "disinstalla",
        "invia", "send", "conferma", "confirm", "bonifico", "trasferisci",
        "esci", "logout", "disconnetti"
    )

    fun evaluate(packageName: String?, actionType: String, targetText: String = ""): PilotRuleResult {
        val pkg = packageName.orEmpty().lowercase()
        val text = targetText.trim().lowercase()

        // 1. Azioni di sola lettura o navigazione sicura
        if (actionType in setOf("read_screen", "go_home", "go_back", "scroll_down", "scroll_up")) {
            return PilotRuleResult(PilotDecision.ALLOW, "Azione sicura")
        }

        // 2. Controllo app sensibili
        if (pkg.isNotEmpty() && blockedPackageKeywords.any { pkg.contains(it) }) {
            return PilotRuleResult(
                PilotDecision.DENY,
                "App sensibile bloccata dalle regole di sicurezza ($packageName)"
            )
        }

        // 3. Controllo testi critici sui click
        if (actionType == "click_text" && text.isNotEmpty()) {
            if (confirmActionKeywords.any { text.contains(it) }) {
                return PilotRuleResult(
                    PilotDecision.REQUIRE_CONFIRM,
                    "Azione critica rilevata sul testo '$targetText': richiesta conferma"
                )
            }
        }

        return PilotRuleResult(PilotDecision.ALLOW, "Consentito")
    }
}
