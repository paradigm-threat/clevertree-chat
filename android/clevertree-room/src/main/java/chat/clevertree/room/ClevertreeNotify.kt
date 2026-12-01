package chat.clevertree.room

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import java.util.concurrent.atomic.AtomicInteger

/**
 * Local IRC message alerts for the APK WebView (no FCM).
 * Tap opens the host launcher activity with a `channel` extra when possible.
 */
object ClevertreeNotify {
    const val CHANNEL_ID = "clevertree.chat"
    private const val CHANNEL_NAME = "Chat messages"
    private val nextId = AtomicInteger(1000)

    fun ensureChannel(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val mgr = context.getSystemService(NotificationManager::class.java) ?: return
        val existing = mgr.getNotificationChannel(CHANNEL_ID)
        if (existing != null) return
        val channel =
            NotificationChannel(
                CHANNEL_ID,
                CHANNEL_NAME,
                NotificationManager.IMPORTANCE_DEFAULT,
            ).apply {
                description = "IRC channel and direct message alerts while Clevertree is connected"
            }
        mgr.createNotificationChannel(channel)
    }

    fun areNotificationsEnabled(context: Context): Boolean {
        return NotificationManagerCompat.from(context).areNotificationsEnabled()
    }

    fun notifyMessage(
        context: Context,
        channel: String,
        nick: String,
        preview: String,
    ) {
        ensureChannel(context)
        if (!areNotificationsEnabled(context)) return
        val title =
            channel.trim().ifEmpty { "Clevertree" }.let { ch ->
                if (nick.isNotBlank()) "$ch · $nick" else ch
            }
        val body = preview.trim().ifEmpty { "New message" }
        val tap =
            (context.packageManager.getLaunchIntentForPackage(context.packageName) ?: Intent()).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
                if (channel.isNotBlank()) {
                    putExtra("channel", channel)
                }
            }
        val flags =
            PendingIntent.FLAG_UPDATE_CURRENT or
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                    PendingIntent.FLAG_IMMUTABLE
                } else {
                    0
                }
        val pending =
            PendingIntent.getActivity(
                context,
                nextId.get(),
                tap,
                flags,
            )
        val notification =
            NotificationCompat.Builder(context, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(title)
                .setContentText(body)
                .setStyle(NotificationCompat.BigTextStyle().bigText(body))
                .setAutoCancel(true)
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setContentIntent(pending)
                .build()
        val id = nextId.incrementAndGet()
        try {
            NotificationManagerCompat.from(context).notify(id, notification)
        } catch (_: SecurityException) {
            // POST_NOTIFICATIONS denied
        }
    }
}
