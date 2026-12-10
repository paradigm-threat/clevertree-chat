package chat.clevertree.geo

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.os.Looper
import androidx.core.content.ContextCompat
import com.google.android.gms.location.LocationCallback
import com.google.android.gms.location.LocationRequest
import com.google.android.gms.location.LocationResult
import com.google.android.gms.location.LocationServices
import com.google.android.gms.location.Priority
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume

/**
 * One-shot Approximate / COARSE location — never FINE, never continuous track.
 * Callers must snap via [Place.snap] before prefs / Open-Meteo.
 */
object CoarseLocation {
    const val PERMISSION = Manifest.permission.ACCESS_COARSE_LOCATION

    fun hasPermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, PERMISSION) ==
            PackageManager.PERMISSION_GRANTED

    /**
     * Returns raw device fix (may be more precise than we store).
     * Timeout / missing Play services → null; caller shows manual city.
     */
    @SuppressLint("MissingPermission")
    suspend fun fetchOnce(context: Context, timeoutMs: Long = 12_000L): Pair<Double, Double>? {
        if (!hasPermission(context)) return null
        val client = LocationServices.getFusedLocationProviderClient(context.applicationContext)

        val last =
            withTimeoutOrNull(timeoutMs / 2) {
                suspendCancellableCoroutine { cont ->
                    client.lastLocation
                        .addOnSuccessListener { loc ->
                            if (cont.isActive) {
                                cont.resume(
                                    if (loc != null) loc.latitude to loc.longitude else null,
                                )
                            }
                        }
                        .addOnFailureListener {
                            if (cont.isActive) cont.resume(null)
                        }
                }
            }
        if (last != null) return last

        return withTimeoutOrNull(timeoutMs) {
            suspendCancellableCoroutine { cont ->
                val request =
                    LocationRequest.Builder(Priority.PRIORITY_BALANCED_POWER_ACCURACY, 2_000L)
                        .setMaxUpdates(1)
                        .setDurationMillis(timeoutMs)
                        .build()
                val callback =
                    object : LocationCallback() {
                        override fun onLocationResult(result: LocationResult) {
                            val loc = result.lastLocation
                            client.removeLocationUpdates(this)
                            if (cont.isActive) {
                                cont.resume(
                                    if (loc != null) loc.latitude to loc.longitude else null,
                                )
                            }
                        }
                    }
                cont.invokeOnCancellation {
                    client.removeLocationUpdates(callback)
                }
                client.requestLocationUpdates(request, callback, Looper.getMainLooper())
                    .addOnFailureListener {
                        if (cont.isActive) cont.resume(null)
                    }
            }
        }
    }
}
