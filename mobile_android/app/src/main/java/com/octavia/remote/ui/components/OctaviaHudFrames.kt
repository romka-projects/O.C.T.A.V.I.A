package com.octavia.remote.ui.components

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathMeasure
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.octavia.remote.ui.theme.OctaviaAmber
import com.octavia.remote.ui.theme.OctaviaAmberBg
import com.octavia.remote.ui.theme.OctaviaAmberBorder
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaBorder
import com.octavia.remote.ui.theme.OctaviaBorderBright
import com.octavia.remote.ui.theme.OctaviaCard
import com.octavia.remote.ui.theme.OctaviaCardDeep
import com.octavia.remote.ui.theme.OctaviaCrimson
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaDangerBg
import com.octavia.remote.ui.theme.OctaviaEmber
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaSurface
import com.octavia.remote.ui.theme.OctaviaTextCyan
import com.octavia.remote.ui.theme.OctaviaTextDim
import com.octavia.remote.ui.theme.OctaviaTextMuted
import com.octavia.remote.ui.theme.OctaviaTextPrimary
import kotlin.math.min

/**
 * Porting Jetpack Compose dei componenti vettoriali smussati a 45° di O.C.T.A.V.I.A. PC
 * (`ui_components/hud_frames.py` e `ui_components/octagon_gauge.py`).
 */

enum class HudButtonAccent {
    AMBER,
    CYAN,
    DANGER,
    NEUTRAL
}

/**
 * Contenitore HUD smussato a 45° (`ChamferedPanel` PC):
 * - sfondo scuro verticale traslucido (#08111B → #040A11)
 * - cornice sottile 1dp ciano (#00E5FF)
 * - corner ticks in ambra (#FF8C00) sugli angoli alto-sinistra e basso-destra.
 */
@Composable
fun OctaviaChamferedPanel(
    modifier: Modifier = Modifier,
    chamfer: Dp = 10.dp,
    active: Boolean = false,
    amberTicks: Boolean = true,
    contentPadding: PaddingValues = PaddingValues(16.dp),
    verticalArrangement: Arrangement.Vertical = Arrangement.spacedBy(12.dp),
    horizontalAlignment: Alignment.Horizontal = Alignment.Start,
    content: @Composable ColumnScope.() -> Unit
) {
    val shape = CutCornerShape(chamfer)
    val borderColor = if (active) OctaviaBorderBright else OctaviaBorder

    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(shape)
            .background(
                brush = Brush.verticalGradient(
                    colors = listOf(OctaviaCard, OctaviaCardDeep)
                )
            )
            .drawWithContent {
                drawContent()
                val c = min(chamfer.toPx(), min(size.width, size.height) * 0.25f)
                val w = size.width
                val h = size.height
                val inset = 0.8f

                val octPath = Path().apply {
                    moveTo(inset + c, inset)
                    lineTo(w - inset - c, inset)
                    lineTo(w - inset, inset + c)
                    lineTo(w - inset, h - inset - c)
                    lineTo(w - inset - c, h - inset)
                    lineTo(inset + c, h - inset)
                    lineTo(inset, h - inset - c)
                    lineTo(inset, inset + c)
                    close()
                }
                drawPath(
                    path = octPath,
                    color = borderColor,
                    style = Stroke(width = 1.2.dp.toPx(), join = StrokeJoin.Miter)
                )

                if (amberTicks) {
                    val arm = min(11.dp.toPx(), c * 1.2f)
                    val tickColor = if (active) OctaviaAmberBright else OctaviaAmber.copy(alpha = 0.82f)
                    val tickStroke = Stroke(
                        width = (if (active) 1.8.dp else 1.5.dp).toPx(),
                        cap = StrokeCap.Square,
                        join = StrokeJoin.Miter
                    )
                    // Alto-sinistra
                    val tl = Path().apply {
                        moveTo(inset, inset + c + arm * 0.6f)
                        lineTo(inset, inset + c)
                        lineTo(inset + c, inset)
                        lineTo(inset + c + arm, inset)
                    }
                    drawPath(tl, color = tickColor, style = tickStroke)

                    // Basso-destra
                    val br = Path().apply {
                        moveTo(w - inset - c - arm, h - inset)
                        lineTo(w - inset - c, h - inset)
                        lineTo(w - inset, h - inset - c)
                        lineTo(w - inset, h - inset - c - arm * 0.6f)
                    }
                    drawPath(br, color = tickColor, style = tickStroke)
                }
            }
            .padding(contentPadding),
        verticalArrangement = verticalArrangement,
        horizontalAlignment = horizontalAlignment,
        content = content
    )
}

/**
 * Intestazione standard delle card HUD O.C.T.A.V.I.A. (`◈ TITOLO` + badge smussato + divider ciano).
 */
@Composable
fun OctaviaSectionHeader(
    title: String,
    badgeText: String? = null,
    badgeColor: Color = OctaviaTextDim,
    modifier: Modifier = Modifier
) {
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Text(
                    text = "◈",
                    style = MaterialTheme.typography.titleMedium,
                    color = OctaviaAmber
                )
                Text(
                    text = title.uppercase(),
                    style = MaterialTheme.typography.titleMedium,
                    color = OctaviaCyan
                )
            }

            if (!badgeText.isNullOrBlank()) {
                OctaviaHudBadge(text = badgeText, color = badgeColor)
            }
        }
        HorizontalDivider(
            thickness = 1.dp,
            color = OctaviaCyan.copy(alpha = 0.22f)
        )
    }
}

/**
 * Badge compatto smussato a 45° per stato/telemetria.
 */
@Composable
fun OctaviaHudBadge(
    text: String,
    color: Color,
    modifier: Modifier = Modifier
) {
    val shape = CutCornerShape(4.dp)
    Box(
        modifier = modifier
            .clip(shape)
            .background(color.copy(alpha = 0.14f))
            .border(1.dp, color.copy(alpha = 0.58f), shape)
            .padding(horizontal = 8.dp, vertical = 3.dp)
    ) {
        Text(
            text = text.uppercase(),
            style = MaterialTheme.typography.labelSmall,
            color = color
        )
    }
}

/**
 * Pulsante HUD smussato a 45° (`ChamferedButton` PC) ottimizzato per ergonomia mobile (>= 48dp).
 * Supporta stati: attivo, disabilitato, in caricamento e varianti dual-accent (AMBER, CYAN, DANGER, NEUTRAL).
 */
@Composable
fun OctaviaChamferedButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    accent: HudButtonAccent = HudButtonAccent.NEUTRAL,
    enabled: Boolean = true,
    isLoading: Boolean = false,
    isActive: Boolean = false,
    minHeight: Dp = 48.dp,
    chamfer: Dp = 6.dp,
    content: @Composable RowScope.() -> Unit
) {
    val shape = CutCornerShape(chamfer)
    val effectiveEnabled = enabled && !isLoading

    val (bgColor, borderColor, tickColor) = when {
        isActive -> Triple(
            OctaviaEmerald.copy(alpha = 0.20f),
            OctaviaEmerald.copy(alpha = 0.85f),
            OctaviaEmerald
        )
        accent == HudButtonAccent.DANGER -> Triple(
            OctaviaDangerBg,
            OctaviaCrimson.copy(alpha = 0.72f),
            OctaviaCrimson
        )
        accent == HudButtonAccent.AMBER -> Triple(
            OctaviaAmberBg,
            OctaviaAmberBorder,
            OctaviaAmberBright
        )
        accent == HudButtonAccent.CYAN -> Triple(
            Color(0xEB051B28),
            OctaviaCyan.copy(alpha = 0.55f),
            OctaviaCyan
        )
        else -> Triple(
            Color(0xEB07111B),
            OctaviaBorder,
            OctaviaAmber.copy(alpha = 0.75f)
        )
    }

    val interactionSource = remember { MutableInteractionSource() }

    Row(
        modifier = modifier
            .height(minHeight)
            .alpha(if (effectiveEnabled) 1f else 0.45f)
            .clip(shape)
            .background(bgColor)
            .drawWithContent {
                drawContent()
                val c = min(chamfer.toPx(), min(size.width, size.height) * 0.32f)
                val w = size.width
                val h = size.height
                val inset = 0.75f

                val poly = Path().apply {
                    moveTo(inset + c, inset)
                    lineTo(w - inset - c, inset)
                    lineTo(w - inset, inset + c)
                    lineTo(w - inset, h - inset - c)
                    lineTo(w - inset - c, h - inset)
                    lineTo(inset + c, h - inset)
                    lineTo(inset, h - inset - c)
                    lineTo(inset, inset + c)
                    close()
                }
                drawPath(
                    path = poly,
                    color = borderColor,
                    style = Stroke(width = 1.15.dp.toPx(), join = StrokeJoin.Miter)
                )
                // Micro accento sullo smusso alto-sinistra
                drawLine(
                    color = tickColor,
                    start = Offset(inset, inset + c),
                    end = Offset(inset + c, inset),
                    strokeWidth = 1.6.dp.toPx()
                )
            }
            .clickable(
                enabled = effectiveEnabled,
                interactionSource = interactionSource,
                indication = null,
                onClick = onClick
            )
            .padding(horizontal = 12.dp),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (isLoading) {
            CircularProgressIndicator(
                modifier = Modifier.size(18.dp),
                color = OctaviaAmberBright,
                strokeWidth = 2.dp
            )
        } else {
            content()
        }
    }
}

/**
 * Pulsante icona compatto smussato a 45° per l'header (`HeaderIconButton` PC).
 */
@Composable
fun OctaviaHeaderIconButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    accent: HudButtonAccent = HudButtonAccent.CYAN,
    size: Dp = 36.dp,
    content: @Composable () -> Unit
) {
    val shape = CutCornerShape(5.dp)
    val (bgColor, borderColor) = when (accent) {
        HudButtonAccent.DANGER -> OctaviaDangerBg to OctaviaCrimson.copy(alpha = 0.65f)
        HudButtonAccent.AMBER -> OctaviaAmberBg to OctaviaAmberBorder
        else -> Color(0xEB07111B) to OctaviaCyan.copy(alpha = 0.48f)
    }

    Box(
        modifier = modifier
            .size(size)
            .clip(shape)
            .background(bgColor)
            .border(1.dp, borderColor, shape)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        content()
    }
}

/**
 * Indicatore non invasivo a 4 barre di qualità segnale + latenza in millisecondi.
 */
@Composable
fun OctaviaSignalIndicator(
    latencyMs: Long?,
    isConnected: Boolean,
    modifier: Modifier = Modifier
) {
    val (litBars, signalColor, qualityLabel) = when {
        !isConnected -> Triple(0, OctaviaCrimson, "OFF")
        latencyMs == null -> Triple(3, OctaviaCyan, "SYNC")
        latencyMs < 60L -> Triple(4, OctaviaEmerald, "OTTIMO")
        latencyMs < 140L -> Triple(3, OctaviaCyan, "BUONO")
        latencyMs < 280L -> Triple(2, OctaviaAmberBright, "MEDIO")
        else -> Triple(1, OctaviaCrimson, "DEBOLE")
    }

    val shape = CutCornerShape(5.dp)
    Row(
        modifier = modifier
            .clip(shape)
            .background(OctaviaSurface)
            .border(1.dp, OctaviaBorder, shape)
            .padding(horizontal = 9.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(7.dp)
    ) {
        Row(
            verticalAlignment = Alignment.Bottom,
            horizontalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            val heights = listOf(4.dp, 7.dp, 10.dp, 13.dp)
            heights.forEachIndexed { idx, barHeight ->
                Box(
                    modifier = Modifier
                        .width(3.dp)
                        .height(barHeight)
                        .background(
                            if (idx < litBars) signalColor else OctaviaTextMuted.copy(alpha = 0.30f)
                        )
                )
            }
        }
        Text(
            text = if (isConnected && latencyMs != null) "${latencyMs}ms" else "--ms",
            style = MaterialTheme.typography.labelSmall,
            color = if (isConnected) signalColor else OctaviaTextMuted
        )
        Text(
            text = qualityLabel,
            style = MaterialTheme.typography.labelSmall,
            color = OctaviaTextDim
        )
    }
}

/**
 * Gauge Ottagonale Vettoriale Jetpack Compose — porting fedele di `ui_components/octagon_gauge.py` (PC):
 * - cornice ottagonale esterna ciano
 * - traccia ambra tenue
 * - barra di progresso perimetrale ambra (#FFA500 / #FF8C00) → rosso-brace (#FF1E00) ad alto carico.
 */
@Composable
fun OctaviaOctagonGauge(
    label: String,
    valueText: String,
    subText: String,
    progress: Float,
    isWarning: Boolean = false,
    modifier: Modifier = Modifier
) {
    val animatedProgress by animateFloatAsState(
        targetValue = progress.coerceIn(0f, 1f),
        animationSpec = tween(durationMillis = 420),
        label = "oct_progress_$label"
    )
    val tileShape = CutCornerShape(7.dp)

    Column(
        modifier = modifier
            .clip(tileShape)
            .background(Color(0xCC050D15))
            .border(1.dp, OctaviaCyan.copy(alpha = 0.18f), tileShape)
            .padding(vertical = 10.dp, horizontal = 8.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Box(
            modifier = Modifier.size(94.dp),
            contentAlignment = Alignment.Center
        ) {
            Canvas(modifier = Modifier.fillMaxSize()) {
                val w = size.width
                val h = size.height

                fun buildOctagon(pad: Float): Path {
                    val l = pad
                    val t = pad
                    val r = w - pad
                    val b = h - pad
                    val cut = (r - l) * 0.28f
                    // Inizio dal basso centrale (ore 6) in senso orario come su PC
                    return Path().apply {
                        moveTo((l + r) * 0.5f, b)
                        lineTo(l + cut, b)
                        lineTo(l, b - cut)
                        lineTo(l, t + cut)
                        lineTo(l + cut, t)
                        lineTo(r - cut, t)
                        lineTo(r, t + cut)
                        lineTo(r, b - cut)
                        lineTo(r - cut, b)
                        close()
                    }
                }

                // 1. Sfondo scuro + bordo strutturale esterno ciano
                val outerOct = buildOctagon(3.dp.toPx())
                drawPath(outerOct, color = Color(0xEE040A11))
                drawPath(
                    outerOct,
                    color = OctaviaCyan.copy(alpha = 0.28f),
                    style = Stroke(width = 1.2.dp.toPx(), join = StrokeJoin.Miter)
                )

                // 2. Traccia perimetrale ambra tenue
                val innerOct = buildOctagon(8.dp.toPx())
                drawPath(
                    innerOct,
                    color = OctaviaAmber.copy(alpha = 0.16f),
                    style = Stroke(width = 4.dp.toPx(), join = StrokeJoin.Miter)
                )

                // 3. Progresso perimetrale dinamico con PathMeasure
                if (animatedProgress > 0.005f) {
                    val measure = PathMeasure()
                    measure.setPath(innerOct, false)
                    val segPath = Path()
                    measure.getSegment(0f, measure.length * animatedProgress, segPath, true)

                    val gradColors = if (isWarning) {
                        listOf(OctaviaAmber, OctaviaEmber, OctaviaCrimson)
                    } else {
                        listOf(OctaviaCyan, OctaviaAmberBright, OctaviaAmber)
                    }
                    val brush = Brush.linearGradient(
                        colors = gradColors,
                        start = Offset(0f, h),
                        end = Offset(w, 0f)
                    )
                    // Glow morbido
                    drawPath(
                        segPath,
                        color = (if (isWarning) OctaviaEmber else OctaviaAmber).copy(alpha = 0.28f),
                        style = Stroke(width = 7.dp.toPx(), cap = StrokeCap.Butt, join = StrokeJoin.Miter)
                    )
                    // Traccia nitida principale
                    drawPath(
                        segPath,
                        brush = brush,
                        style = Stroke(width = 4.dp.toPx(), cap = StrokeCap.Butt, join = StrokeJoin.Miter)
                    )
                }
            }

            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(
                    text = valueText,
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    color = OctaviaTextPrimary
                )
                if (subText.isNotBlank()) {
                    Text(
                        text = subText,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = 10.sp,
                        color = if (isWarning) OctaviaCrimson else OctaviaAmberBright
                    )
                }
            }
        }

        Text(
            text = label.uppercase(),
            style = MaterialTheme.typography.labelSmall,
            color = OctaviaTextCyan
        )
    }
}
