package com.octavia.remote.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

// ── Palette Ufficiale Dual-Accent O.C.T.A.V.I.A. (allineata a ui_components/theme.py & hud_frames.py) ──
val OctaviaObsidian = Color(0xFF00060A)          // C.BG — sfondo HUD scuro
val OctaviaSurface = Color(0xFF040A11)           // superficie profonda / input
val OctaviaCard = Color(0xFF08111B)              // ChamferedPanel top gradient
val OctaviaCardDeep = Color(0xFF040A11)          // ChamferedPanel bottom gradient
val OctaviaCardElev = Color(0xFF0A1622)          // header trapezoidale / card rialzata

val OctaviaBorder = Color(0x4700E5FF)            // rgba(0, 229, 255, 0.28) — C.CYAN_BORDER
val OctaviaBorderBright = Color(0xAA00E5FF)      // rgba(0, 229, 255, 0.67) — C.CYAN_BORDER_HOVER
val OctaviaCyan = Color(0xFF00E5FF)              // C.CYAN_STRUCT
val OctaviaCyanSoft = Color(0xFF00D4FF)          // C.PRI
val OctaviaCyanGhost = Color(0x1A00E5FF)

val OctaviaAmber = Color(0xFFFF8C00)             // C.AMBER_CORE
val OctaviaAmberBright = Color(0xFFFFA500)       // C.AMBER_BRIGHT
val OctaviaAmberBorder = Color(0xAAFF8C00)       // C.AMBER_BORDER
val OctaviaAmberGlow = Color(0x2EFF8C00)         // C.AMBER_GLOW
val OctaviaAmberBg = Color(0xE6341C09)           // riempimento pulsante ambra attivo

val OctaviaEmerald = Color(0xFF00FF88)           // C.GREEN — stato connesso/attivo
val OctaviaEmeraldDim = Color(0x2200FF88)

val OctaviaCrimson = Color(0xFFFF3355)           // C.RED — errori / azioni critiche
val OctaviaEmber = Color(0xFFFF1E00)             // C.EMBER_RED — fine gradiente gauge
val OctaviaDangerBg = Color(0xE6380C12)          // riempimento pulsante critico

// Mantenuto per retrocompatibilità di importazioni esistenti (allineato al nuovo accento ambra brillante)
val OctaviaViolet = Color(0xFFFFA500)

val OctaviaTextPrimary = Color(0xFFF2F7FA)       // HUD_THEME["text_bright"]
val OctaviaTextCyan = Color(0xFFD8F8FF)          // C.WHITE
val OctaviaTextDim = Color(0xFF9FB6C3)           // C.CYAN_MUTED
val OctaviaTextMuted = Color(0xFF5C8498)         // etichette secondarie

private val OctaviaDarkColorScheme = darkColorScheme(
    primary = OctaviaCyan,
    onPrimary = OctaviaObsidian,
    secondary = OctaviaAmber,
    onSecondary = OctaviaObsidian,
    tertiary = OctaviaEmerald,
    onTertiary = OctaviaObsidian,
    background = OctaviaObsidian,
    onBackground = OctaviaTextPrimary,
    surface = OctaviaSurface,
    onSurface = OctaviaTextPrimary,
    surfaceVariant = OctaviaCard,
    onSurfaceVariant = OctaviaTextDim,
    outline = OctaviaBorder,
    error = OctaviaCrimson,
    onError = Color.White
)

private val OctaviaTypography = Typography(
    titleLarge = TextStyle(
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.Bold,
        fontSize = 19.sp,
        letterSpacing = 2.0.sp
    ),
    titleMedium = TextStyle(
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.Bold,
        fontSize = 13.sp,
        letterSpacing = 1.4.sp
    ),
    titleSmall = TextStyle(
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.Bold,
        fontSize = 12.sp,
        letterSpacing = 1.2.sp
    ),
    bodyMedium = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.Normal,
        fontSize = 14.sp,
        lineHeight = 20.sp
    ),
    bodySmall = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.Normal,
        fontSize = 12.5.sp,
        lineHeight = 18.sp
    ),
    labelMedium = TextStyle(
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.Bold,
        fontSize = 12.sp,
        letterSpacing = 0.9.sp
    ),
    labelSmall = TextStyle(
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.SemiBold,
        fontSize = 10.5.sp,
        letterSpacing = 0.7.sp
    )
)

@Composable
fun OctaviaRemoteTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = OctaviaDarkColorScheme,
        typography = OctaviaTypography,
        content = content
    )
}
