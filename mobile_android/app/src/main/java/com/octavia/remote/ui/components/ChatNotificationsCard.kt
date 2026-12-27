package com.octavia.remote.ui.components

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import com.octavia.remote.network.ChatMessageItem
import com.octavia.remote.network.NotificationItem
import com.octavia.remote.network.PendingApprovalItem
import com.octavia.remote.ui.theme.OctaviaAmber
import com.octavia.remote.ui.theme.OctaviaAmberBg
import com.octavia.remote.ui.theme.OctaviaAmberBorder
import com.octavia.remote.ui.theme.OctaviaAmberBright
import com.octavia.remote.ui.theme.OctaviaBorder
import com.octavia.remote.ui.theme.OctaviaCrimson
import com.octavia.remote.ui.theme.OctaviaCyan
import com.octavia.remote.ui.theme.OctaviaEmerald
import com.octavia.remote.ui.theme.OctaviaSurface
import com.octavia.remote.ui.theme.OctaviaTextDim
import com.octavia.remote.ui.theme.OctaviaTextMuted
import com.octavia.remote.ui.theme.OctaviaTextPrimary

/**
 * Layout verticale impilato coerente con il nuovo HUD PC O.C.T.A.V.I.A.:
 *   1) Blocco superiore compatto **Log & Notifiche** (collassabile con badge e pulsante Svuota)
 *   2) Blocco inferiore **Chat Dialogo** (con interruttore Nascondi/Mostra fluido)
 */
@Composable
fun StackedChannelsSection(
    notifications: List<NotificationItem>,
    unreadNotifications: Int,
    isNotificationsCollapsed: Boolean,
    chatMessages: List<ChatMessageItem>,
    isChatVisible: Boolean,
    onToggleNotificationsCollapsed: () -> Unit,
    onClearNotifications: () -> Unit,
    onToggleChatVisibility: () -> Unit,
    pendingApprovals: List<PendingApprovalItem> = emptyList(),
    onResolveApproval: (String, Boolean) -> Unit = { _, _ -> },
    modifier: Modifier = Modifier
) {
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        if (pendingApprovals.isNotEmpty()) {
            PendingApprovalsCard(
                approvals = pendingApprovals,
                onResolve = onResolveApproval
            )
        }

        NotificationFeedCard(
            notifications = notifications,
            unreadCount = unreadNotifications,
            isCollapsed = isNotificationsCollapsed,
            onToggleCollapsed = onToggleNotificationsCollapsed,
            onClear = onClearNotifications
        )

        ChatDialogCard(
            messages = chatMessages,
            isChatVisible = isChatVisible,
            onToggleChatVisibility = onToggleChatVisibility
        )
    }
}

@Composable
fun PendingApprovalsCard(
    approvals: List<PendingApprovalItem>,
    onResolve: (String, Boolean) -> Unit,
    modifier: Modifier = Modifier
) {
    OctaviaChamferedPanel(
        modifier = modifier,
        active = true,
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Text(
                text = "◈",
                style = MaterialTheme.typography.titleSmall,
                color = OctaviaCrimson
            )
            Text(
                text = "APPROVAZIONI IN ATTESA",
                style = MaterialTheme.typography.titleSmall,
                color = OctaviaAmberBright
            )
            OctaviaHudBadge(
                text = approvals.size.toString(),
                color = OctaviaCrimson
            )
        }

        approvals.forEach { item ->
            val cardShape = CutCornerShape(6.dp)
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(cardShape)
                    .background(OctaviaSurface)
                    .border(1.dp, OctaviaAmberBorder, cardShape)
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = item.action,
                        style = MaterialTheme.typography.titleSmall,
                        color = OctaviaTextPrimary
                    )
                    if (item.remainingSeconds > 0) {
                        Text(
                            text = "${item.remainingSeconds}s",
                            style = MaterialTheme.typography.labelSmall,
                            color = OctaviaAmber
                        )
                    }
                }
                if (item.details.isNotBlank()) {
                    Text(
                        text = item.details,
                        style = MaterialTheme.typography.bodySmall,
                        color = OctaviaTextMuted
                    )
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    OctaviaChamferedButton(
                        onClick = { onResolve(item.requestId, true) },
                        accent = HudButtonAccent.CYAN,
                        minHeight = 36.dp,
                        chamfer = 5.dp,
                        modifier = Modifier.weight(1f)
                    ) {
                        Text(
                            text = "APPROVA",
                            style = MaterialTheme.typography.labelSmall,
                            color = OctaviaEmerald
                        )
                    }
                    OctaviaChamferedButton(
                        onClick = { onResolve(item.requestId, false) },
                        accent = HudButtonAccent.DANGER,
                        minHeight = 36.dp,
                        chamfer = 5.dp,
                        modifier = Modifier.weight(1f)
                    ) {
                        Text(
                            text = "RIFIUTA",
                            style = MaterialTheme.typography.labelSmall,
                            color = OctaviaCrimson
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun NotificationFeedCard(
    notifications: List<NotificationItem>,
    unreadCount: Int,
    isCollapsed: Boolean,
    onToggleCollapsed: () -> Unit,
    onClear: () -> Unit,
    modifier: Modifier = Modifier
) {
    val badgeValue = if (isCollapsed && unreadCount > 0) unreadCount else notifications.size
    val badgeColor = when {
        isCollapsed && unreadCount > 0 -> OctaviaAmberBright
        notifications.isNotEmpty() -> OctaviaCyan
        else -> OctaviaTextDim
    }

    OctaviaChamferedPanel(
        modifier = modifier,
        active = !isCollapsed && notifications.isNotEmpty(),
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Text(
                    text = "◈",
                    style = MaterialTheme.typography.titleSmall,
                    color = OctaviaAmber
                )
                Text(
                    text = "LOG & NOTIFICHE",
                    style = MaterialTheme.typography.titleSmall,
                    color = OctaviaCyan
                )
                OctaviaHudBadge(
                    text = badgeValue.toString(),
                    color = badgeColor
                )
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                if (notifications.isNotEmpty()) {
                    TextButton(
                        onClick = onClear,
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp)
                    ) {
                        Text(
                            text = "SVUOTA",
                            style = MaterialTheme.typography.labelSmall,
                            color = OctaviaCrimson
                        )
                    }
                }
                OctaviaHeaderIconButton(
                    onClick = onToggleCollapsed,
                    accent = HudButtonAccent.CYAN,
                    size = 32.dp
                ) {
                    Icon(
                        imageVector = if (isCollapsed) Icons.Default.KeyboardArrowDown else Icons.Default.KeyboardArrowUp,
                        contentDescription = if (isCollapsed) "Espandi notifiche" else "Comprimi notifiche",
                        tint = OctaviaCyan,
                        modifier = Modifier.size(18.dp)
                    )
                }
            }
        }

        AnimatedVisibility(
            visible = !isCollapsed,
            enter = expandVertically() + fadeIn(),
            exit = shrinkVertically() + fadeOut()
        ) {
            if (notifications.isEmpty()) {
                Text(
                    text = "Nessun evento di sistema, comando o promemoria in coda.",
                    style = MaterialTheme.typography.bodySmall,
                    color = OctaviaTextMuted,
                    modifier = Modifier.padding(vertical = 6.dp)
                )
            } else {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(max = 175.dp)
                        .verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    notifications.asReversed().forEach { notif ->
                        NotificationCardItem(notif = notif)
                    }
                }
            }
        }
    }
}

@Composable
fun ChatDialogCard(
    messages: List<ChatMessageItem>,
    isChatVisible: Boolean,
    onToggleChatVisibility: () -> Unit,
    modifier: Modifier = Modifier
) {
    OctaviaChamferedPanel(
        modifier = modifier,
        active = isChatVisible && messages.isNotEmpty(),
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Text(
                    text = "◈",
                    style = MaterialTheme.typography.titleSmall,
                    color = OctaviaAmber
                )
                Text(
                    text = "CHAT DIALOGO",
                    style = MaterialTheme.typography.titleSmall,
                    color = OctaviaCyan
                )
            }

            OctaviaChamferedButton(
                onClick = onToggleChatVisibility,
                accent = if (isChatVisible) HudButtonAccent.CYAN else HudButtonAccent.NEUTRAL,
                minHeight = 34.dp,
                chamfer = 5.dp
            ) {
                Icon(
                    imageVector = if (isChatVisible) Icons.Default.VisibilityOff else Icons.Default.Visibility,
                    contentDescription = if (isChatVisible) "Nascondi chat" else "Mostra chat",
                    tint = if (isChatVisible) OctaviaCyan else OctaviaTextDim,
                    modifier = Modifier.size(15.dp)
                )
                Spacer(modifier = Modifier.width(6.dp))
                Text(
                    text = if (isChatVisible) "NASCONDI" else "MOSTRA",
                    style = MaterialTheme.typography.labelSmall,
                    color = if (isChatVisible) OctaviaCyan else OctaviaTextDim
                )
            }
        }

        AnimatedVisibility(
            visible = isChatVisible,
            enter = expandVertically() + fadeIn(),
            exit = shrinkVertically() + fadeOut()
        ) {
            DialogueFeed(messages = messages)
        }
    }
}

@Composable
private fun DialogueFeed(messages: List<ChatMessageItem>) {
    if (messages.isEmpty()) {
        Text(
            text = "Nessun messaggio nel dialogo. Invia un comando a O.C.T.A.V.I.A. dal pannello qui sotto.",
            style = MaterialTheme.typography.bodySmall,
            color = OctaviaTextMuted,
            modifier = Modifier.padding(vertical = 8.dp)
        )
        return
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(max = 225.dp)
            .verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        messages.takeLast(25).forEach { msg ->
            val align = if (msg.isUser) Alignment.End else Alignment.Start
            val bg = if (msg.isUser) OctaviaAmberBg.copy(alpha = 0.72f) else OctaviaSurface
            val borderCol = if (msg.isUser) OctaviaAmberBorder else OctaviaBorder
            val headerCol = if (msg.isUser) OctaviaAmberBright else OctaviaCyan
            val bubbleShape = CutCornerShape(6.dp)

            Column(
                modifier = Modifier.fillMaxWidth(),
                horizontalAlignment = align
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth(0.92f)
                        .clip(bubbleShape)
                        .background(bg)
                        .border(1.dp, borderCol, bubbleShape)
                        .padding(horizontal = 11.dp, vertical = 8.dp),
                    verticalArrangement = Arrangement.spacedBy(3.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text(
                            text = if (msg.isUser) "OPERATORE" else "O.C.T.A.V.I.A.",
                            style = MaterialTheme.typography.labelSmall,
                            color = headerCol
                        )
                        if (msg.time.isNotBlank()) {
                            Text(
                                text = msg.time,
                                style = MaterialTheme.typography.labelSmall,
                                color = OctaviaTextMuted
                            )
                        }
                    }
                    Text(
                        text = msg.text,
                        style = MaterialTheme.typography.bodyMedium,
                        color = OctaviaTextPrimary
                    )
                }
            }
        }
    }
}

@Composable
private fun NotificationCardItem(notif: NotificationItem) {
    val accent: Color = when (notif.category.uppercase()) {
        "Z.O.N.E." -> OctaviaEmerald
        "PROACTIVE" -> OctaviaAmberBright
        "REMINDER" -> OctaviaAmber
        "ERROR", "ERR", "CRITICAL" -> OctaviaCrimson
        else -> OctaviaCyan
    }

    val itemShape = CutCornerShape(5.dp)
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(itemShape)
            .background(OctaviaSurface)
            .border(1.dp, accent.copy(alpha = 0.34f), itemShape)
            .padding(end = 10.dp, top = 7.dp, bottom = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(9.dp)
    ) {
        Box(
            modifier = Modifier
                .width(3.dp)
                .heightIn(min = 30.dp)
                .background(accent)
        )
        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(3.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Box(
                    modifier = Modifier
                        .clip(CutCornerShape(3.dp))
                        .background(accent.copy(alpha = 0.16f))
                        .padding(horizontal = 6.dp, vertical = 1.dp)
                ) {
                    Text(
                        text = notif.category.uppercase(),
                        style = MaterialTheme.typography.labelSmall,
                        color = accent
                    )
                }
                if (notif.time.isNotBlank()) {
                    Text(
                        text = notif.time,
                        style = MaterialTheme.typography.labelSmall,
                        color = OctaviaTextMuted
                    )
                }
            }
            Text(
                text = notif.text,
                style = MaterialTheme.typography.bodySmall,
                color = OctaviaTextPrimary
            )
        }
    }
}
