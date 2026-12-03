package chat.clevertree.room

import android.content.Context
import android.content.SharedPreferences
import android.util.Log
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import org.json.JSONObject

/** SMB credentials — EncryptedSharedPreferences when Keystore works; plain fallback on TV quirks. */
object ClevertreeNetworkCreds {
    private const val TAG = "ClevertreeNetworkCreds"
    private const val PREFS = "clevertree_network_creds"
    private const val PREFS_FALLBACK = "clevertree_network_creds_fallback"
    private const val KEY_PREFIX = "smb:"

    @Volatile private var cached: SharedPreferences? = null
    @Volatile private var useFallbackOnly = false

    private fun fallbackPrefs(context: Context): SharedPreferences =
        context.applicationContext.getSharedPreferences(PREFS_FALLBACK, Context.MODE_PRIVATE)

    private fun encryptedPrefs(context: Context): SharedPreferences? {
        return try {
            val master =
                MasterKey.Builder(context.applicationContext)
                    .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
                    .build()
            EncryptedSharedPreferences.create(
                context.applicationContext,
                PREFS,
                master,
                EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
            )
        } catch (t: Throwable) {
            Log.w(TAG, "EncryptedSharedPreferences unavailable; using fallback", t)
            null
        }
    }

    private fun prefs(context: Context): SharedPreferences {
        cached?.let { return it }
        synchronized(this) {
            cached?.let { return it }
            if (useFallbackOnly) {
                val fb = fallbackPrefs(context)
                cached = fb
                return fb
            }
            val enc = encryptedPrefs(context)
            if (enc != null) {
                // Probe — some TVs NPE on first write (null SecretKey) even after create succeeds.
                try {
                    enc.edit().putString("__probe__", "1").commit()
                    enc.edit().remove("__probe__").commit()
                    cached = enc
                    return enc
                } catch (t: Throwable) {
                    Log.w(TAG, "Encrypted prefs probe failed; clearing and falling back", t)
                    try {
                        context.applicationContext.deleteSharedPreferences(PREFS)
                    } catch (_: Throwable) {
                    }
                    useFallbackOnly = true
                }
            } else {
                useFallbackOnly = true
            }
            val fb = fallbackPrefs(context)
            cached = fb
            return fb
        }
    }

    private fun withPrefs(
        context: Context,
        block: (SharedPreferences) -> Unit,
    ) {
        try {
            block(prefs(context))
        } catch (t: Throwable) {
            Log.w(TAG, "prefs op failed; forcing fallback", t)
            synchronized(this) {
                useFallbackOnly = true
                cached = null
                try {
                    context.applicationContext.deleteSharedPreferences(PREFS)
                } catch (_: Throwable) {
                }
            }
            block(prefs(context))
        }
    }

    fun saveSmb(
        context: Context,
        connectionId: String,
        host: String,
        share: String,
        username: String,
        password: String,
        label: String,
    ) {
        val o =
            JSONObject()
                .put("host", host)
                .put("share", share)
                .put("username", username)
                .put("password", password)
                .put("label", label)
        withPrefs(context) { p ->
            p.edit().putString(KEY_PREFIX + connectionId, o.toString()).apply()
        }
    }

    fun loadSmb(context: Context, connectionId: String): JSONObject? {
        return try {
            val raw = prefs(context).getString(KEY_PREFIX + connectionId, null) ?: return null
            JSONObject(raw)
        } catch (t: Throwable) {
            Log.w(TAG, "loadSmb failed", t)
            synchronized(this) {
                useFallbackOnly = true
                cached = null
            }
            try {
                val raw = prefs(context).getString(KEY_PREFIX + connectionId, null) ?: return null
                JSONObject(raw)
            } catch (_: Throwable) {
                null
            }
        }
    }

    fun forgetSmb(context: Context, connectionId: String) {
        withPrefs(context) { p ->
            p.edit().remove(KEY_PREFIX + connectionId).apply()
        }
    }
}
