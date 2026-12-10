package chat.clevertree.geo

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Native Compose weather unit — **no WebView**. Single location only.
 * Fixed place skips enable UI; otherwise prefs / enable form.
 * Approximate location = one-shot COARSE + 0.1° snap; denial → manual city.
 * Default auto-refresh every [WeatherConfig.refreshSec] (900s); 0 disables.
 */
@Composable
fun WeatherView(
    config: WeatherConfig,
    modifier: Modifier = Modifier,
    lang: String = "en",
    savedPrefs: WeatherPrefs? = null,
    onPrefsChange: (WeatherPrefs?) -> Unit = {},
) {
    val context = LocalContext.current
    var place by remember { mutableStateOf<Place?>(config.place) }
    var forecast by remember { mutableStateOf<WeatherForecast?>(null) }
    var mode by remember { mutableStateOf(config.view) }
    var error by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(false) }
    var fullscreen by remember { mutableStateOf(false) }
    var enableQuery by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val locked = config.place != null || !config.placeQuery.isNullOrBlank()

    fun load(p: Place, quiet: Boolean = false) {
        place = p
        if (!quiet) {
            loading = true
            error = null
        }
        scope.launch {
            val fc =
                withContext(Dispatchers.IO) {
                    runCatching { OpenMeteo.forecast(p.lat, p.lon, config.units) }.getOrNull()
                }
            if (!quiet) loading = false
            if (fc == null) {
                if (!quiet) error = "Could not load forecast."
            } else {
                forecast = fc.copy(placeLabel = p.label.ifBlank { fc.placeLabel })
            }
        }
    }

    fun persistAndLoad(p: Place) {
        val snapped = Place.snap(p.lat, p.lon, p.label.ifBlank { null }) ?: p
        onPrefsChange(
            WeatherPrefs(
                place = snapped.label,
                lat = snapped.lat,
                lon = snapped.lon,
                units = config.units,
                provider = config.provider,
                view = mode.name.lowercase(),
            ),
        )
        load(snapped)
    }

    fun applyCoarseFix(lat: Double, lon: Double) {
        scope.launch {
            loading = true
            error = null
            val label =
                withContext(Dispatchers.IO) {
                    val snappedLat = Place.snapCoord(lat)
                    val snappedLon = Place.snapCoord(lon)
                    OpenMeteo.reverseLabel(snappedLat, snappedLon, lang)
                        ?: "Approximate location"
                }
            val snapped = Place.snap(lat, lon, label)
            loading = false
            if (snapped == null) {
                error = "Could not use approximate location. Enter a city."
            } else {
                persistAndLoad(snapped)
            }
        }
    }

    val permissionLauncher =
        rememberLauncherForActivityResult(
            ActivityResultContracts.RequestPermission(),
        ) { granted ->
            if (!granted) {
                error = "Location denied — enter a city instead."
                return@rememberLauncherForActivityResult
            }
            scope.launch {
                loading = true
                error = null
                val fix = withContext(Dispatchers.IO) { CoarseLocation.fetchOnce(context) }
                loading = false
                if (fix == null) {
                    error = "Could not get approximate location. Enter a city."
                } else {
                    applyCoarseFix(fix.first, fix.second)
                }
            }
        }

    fun requestApproximateLocation() {
        if (CoarseLocation.hasPermission(context)) {
            scope.launch {
                loading = true
                error = null
                val fix = withContext(Dispatchers.IO) { CoarseLocation.fetchOnce(context) }
                loading = false
                if (fix == null) {
                    error = "Could not get approximate location. Enter a city."
                } else {
                    applyCoarseFix(fix.first, fix.second)
                }
            }
        } else {
            permissionLauncher.launch(CoarseLocation.PERMISSION)
        }
    }

    LaunchedEffect(config.place, config.placeQuery, savedPrefs) {
        when {
            config.place != null -> {
                Place.snap(config.place.lat, config.place.lon, config.place.label)?.let { load(it) }
            }
            !config.placeQuery.isNullOrBlank() -> {
                val hits =
                    withContext(Dispatchers.IO) {
                        OpenMeteo.geocode(config.placeQuery!!, lang)
                    }
                val hit = hits.firstOrNull()
                if (hit != null) {
                    Place.snap(hit.lat, hit.lon, hit.label)?.let { load(it) }
                } else {
                    error = "Could not find that place."
                }
            }
            savedPrefs != null -> {
                Place.snap(savedPrefs.lat, savedPrefs.lon, savedPrefs.place)?.let { load(it) }
            }
        }
    }

    LaunchedEffect(place, config.refreshSec) {
        val p = place ?: return@LaunchedEffect
        val sec = config.refreshSec
        if (sec <= 0L) return@LaunchedEffect
        while (isActive) {
            delay(sec * 1000L)
            load(p, quiet = true)
        }
    }

    Column(
        modifier =
            modifier
                .fillMaxWidth()
                .background(Color(0xFFF7F7F7))
                .padding(10.dp),
    ) {
        when {
            loading -> BasicText("Loading…", style = TextStyle(fontSize = 13.sp))
            place == null && !locked -> {
                BasicText(
                    "Enable weather — city or approximate location",
                    style = TextStyle(fontSize = 13.sp),
                )
                if (error != null) {
                    BasicText(error!!, style = TextStyle(color = Color(0xFFAA4400), fontSize = 12.sp))
                }
                Row(
                    Modifier.padding(top = 6.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    BasicTextField(
                        value = enableQuery,
                        onValueChange = { enableQuery = it },
                        modifier =
                            Modifier
                                .weight(1f)
                                .background(Color.White)
                                .padding(8.dp),
                        singleLine = true,
                        textStyle = TextStyle(fontSize = 14.sp),
                        cursorBrush = SolidColor(Color.Black),
                        decorationBox = { inner ->
                            if (enableQuery.isEmpty()) {
                                BasicText("City…", style = TextStyle(color = Color.Gray, fontSize = 14.sp))
                            }
                            inner()
                        },
                    )
                    Box(
                        Modifier
                            .clickable {
                                scope.launch {
                                    val hits =
                                        withContext(Dispatchers.IO) {
                                            OpenMeteo.geocode(enableQuery, lang)
                                        }
                                    val hit = hits.firstOrNull()
                                    if (hit == null) {
                                        error = "No matches."
                                    } else {
                                        persistAndLoad(hit)
                                    }
                                }
                            }
                            .background(Color(0xFF2A5A3A))
                            .padding(horizontal = 10.dp, vertical = 8.dp),
                    ) {
                        BasicText("Save", style = TextStyle(color = Color.White, fontSize = 13.sp))
                    }
                }
                Box(
                    Modifier
                        .padding(top = 8.dp)
                        .clickable { requestApproximateLocation() }
                        .background(Color(0xFF1E3A5F))
                        .padding(horizontal = 10.dp, vertical = 8.dp),
                ) {
                    BasicText(
                        "Use approximate location",
                        style = TextStyle(color = Color.White, fontSize = 13.sp),
                    )
                }
                BasicText(
                    "Uses coarse location once; coords snapped to ~11 km. Denial keeps city entry.",
                    modifier = Modifier.padding(top = 4.dp),
                    style = TextStyle(fontSize = 11.sp, color = Color.Gray),
                )
            }
            error != null && forecast == null ->
                BasicText(error!!, style = TextStyle(color = Color(0xFFAA4400), fontSize = 13.sp))
            forecast != null -> {
                val fc = forecast!!
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    BasicText(
                        fc.placeLabel.ifBlank { "Weather" },
                        style = TextStyle(fontWeight = FontWeight.SemiBold, fontSize = 13.sp),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (mode == WeatherViewMode.WEEK) {
                            Box(Modifier.clickable { mode = WeatherViewMode.RADAR }) {
                                BasicText("Radar", style = TextStyle(fontSize = 12.sp))
                            }
                        } else {
                            Box(Modifier.clickable { mode = WeatherViewMode.WEEK }) {
                                BasicText("Week", style = TextStyle(fontSize = 12.sp))
                            }
                        }
                        Box(Modifier.clickable { fullscreen = true }) {
                            BasicText("⛶", style = TextStyle(fontSize = 14.sp))
                        }
                    }
                }
                if (mode == WeatherViewMode.WEEK) {
                    Row(
                        Modifier
                            .padding(top = 6.dp)
                            .horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        fc.daily.forEach { d ->
                            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                BasicText(d.date.takeLast(5), style = TextStyle(fontSize = 11.sp))
                                BasicText(Wmo.icon(d.code), style = TextStyle(fontSize = 18.sp))
                                BasicText(
                                    "${d.high.toInt()}°",
                                    style = TextStyle(fontWeight = FontWeight.SemiBold, fontSize = 12.sp),
                                )
                                BasicText(
                                    "${d.low.toInt()}°",
                                    style = TextStyle(fontSize = 11.sp, color = Color.Gray),
                                )
                            }
                        }
                    }
                } else {
                    Box(
                        Modifier
                            .fillMaxWidth()
                            .height(200.dp)
                            .padding(top = 6.dp)
                            .background(Color(0xFFDCE6DF))
                            .clickable { fullscreen = true }
                            .padding(8.dp),
                    ) {
                        BasicText(
                            "Radar @ ${place?.label ?: ""} (${place?.lat}, ${place?.lon})\n" +
                                "Weather data by RainViewer — tap for fullscreen",
                            style = TextStyle(fontSize = 12.sp),
                        )
                    }
                }
                BasicText(
                    listOfNotNull(fc.attribution, "Weather data by RainViewer").joinToString(" · "),
                    modifier = Modifier.padding(top = 6.dp),
                    style = TextStyle(fontSize = 11.sp, color = Color.Gray),
                )
            }
        }
    }

    if (fullscreen && place != null && forecast != null) {
        WeatherFullscreen(
            place = place!!,
            forecast = forecast!!,
            onClose = { fullscreen = false },
        )
    }
}

data class WeatherPrefs(
    val place: String,
    val lat: Double,
    val lon: Double,
    val units: String = "metric",
    val provider: String = "open-meteo",
    val view: String = "week",
)

@Composable
private fun WeatherFullscreen(
    place: Place,
    forecast: WeatherForecast,
    onClose: () -> Unit,
) {
    Dialog(
        onDismissRequest = onClose,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Column(
            Modifier
                .fillMaxSize()
                .background(Color(0xFF111111)),
        ) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .background(Color(0xFF1A1A1A))
                    .padding(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(Modifier.clickable(onClick = onClose).padding(8.dp)) {
                    BasicText("×", style = TextStyle(color = Color.White, fontSize = 22.sp))
                }
                Column(Modifier.weight(1f)) {
                    BasicText(
                        forecast.placeLabel.ifBlank { place.label },
                        style = TextStyle(color = Color.White, fontWeight = FontWeight.SemiBold),
                    )
                    val cur =
                        buildString {
                            forecast.currentTemp?.let { append("${it.toInt()}° · ") }
                            append(forecast.currentSummary)
                        }
                    BasicText(cur, style = TextStyle(color = Color(0xFFCCCCCC), fontSize = 12.sp))
                    Row(
                        Modifier.padding(top = 4.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        forecast.daily.take(7).forEach { d ->
                            BasicText(
                                "${Wmo.icon(d.code)} ${d.high.toInt()}°/${d.low.toInt()}°",
                                style = TextStyle(color = Color.White, fontSize = 11.sp),
                            )
                        }
                    }
                }
            }
            Box(
                Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .background(Color(0xFF1E2A24))
                    .padding(16.dp),
            ) {
                BasicText(
                    "Fullscreen radar @ ${place.lat}, ${place.lon}\nWeather data by RainViewer\n${forecast.attribution}",
                    style = TextStyle(color = Color.White, fontSize = 13.sp),
                )
            }
        }
    }
}
