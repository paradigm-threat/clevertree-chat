package chat.clevertree.geo

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Native Compose maps unit — **no WebView**.
 * Preview sizes → fullscreen pan/zoom (gesture) + Open-Meteo search.
 */
@Composable
fun MapView(
    config: MapConfig,
    modifier: Modifier = Modifier,
    lang: String = "en",
) {
    var pins by remember { mutableStateOf(config.pins) }
    var fullscreen by remember { mutableStateOf(false) }
    val height =
        when (config.size) {
            MapSize.S -> 120.dp
            MapSize.M -> 180.dp
            MapSize.FULL -> 280.dp
        }

    LaunchedEffect(config.srcUrl, config.pins) {
        val base = config.pins.toMutableList()
        val url = config.srcUrl?.trim().orEmpty()
        if (url.isNotEmpty()) {
            val more =
                withContext(Dispatchers.IO) {
                    runCatching {
                        val text = httpGet(url) ?: return@runCatching emptyList()
                        when {
                            url.contains(".json", ignoreCase = true) ||
                                text.trimStart().startsWith("{") -> GeoParsers.parseGeoJson(text)
                            else -> GeoParsers.parseKml(text)
                        }
                    }.getOrDefault(emptyList())
                }
            pins = base + more
        } else {
            pins = base
        }
    }

    Box(
        modifier =
            modifier
                .fillMaxWidth()
                .height(height)
                .background(Color(0xFFDCE6DF))
                .clickable { fullscreen = true }
                .padding(8.dp),
    ) {
        Column {
            androidx.compose.foundation.text.BasicText(
                "Map",
                style = TextStyle(fontWeight = FontWeight.SemiBold, fontSize = 13.sp),
            )
            androidx.compose.foundation.text.BasicText(
                if (pins.isEmpty()) "Tap to open"
                else pins.joinToString(" · ") { it.label.ifBlank { "${it.lat},${it.lon}" } },
                style = TextStyle(fontSize = 12.sp),
            )
        }
        androidx.compose.foundation.text.BasicText(
            "Open map",
            modifier = Modifier.align(Alignment.BottomEnd),
            style = TextStyle(fontSize = 11.sp, color = Color.White),
        )
    }

    if (fullscreen) {
        MapFullscreen(
            pins = pins,
            searchEnabled = config.searchEnabled,
            lang = lang,
            onClose = { fullscreen = false },
            onPins = { pins = it },
        )
    }
}

@Composable
private fun MapFullscreen(
    pins: List<Place>,
    searchEnabled: Boolean,
    lang: String,
    onClose: () -> Unit,
    onPins: (List<Place>) -> Unit,
) {
    var scale by remember { mutableFloatStateOf(1f) }
    var offsetX by remember { mutableFloatStateOf(0f) }
    var offsetY by remember { mutableFloatStateOf(0f) }
    var query by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val rtl = LocalLayoutDirection.current == LayoutDirection.Rtl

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
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Box(Modifier.clickable(onClick = onClose).padding(8.dp)) {
                    androidx.compose.foundation.text.BasicText(
                        "×",
                        style = TextStyle(color = Color.White, fontSize = 22.sp),
                    )
                }
                if (searchEnabled) {
                    BasicTextField(
                        value = query,
                        onValueChange = { query = it },
                        modifier =
                            Modifier
                                .weight(1f)
                                .background(Color(0xFF222222))
                                .padding(8.dp),
                        singleLine = true,
                        textStyle = TextStyle(color = Color.White, fontSize = 14.sp),
                        cursorBrush = SolidColor(Color.White),
                        decorationBox = { inner ->
                            if (query.isEmpty()) {
                                androidx.compose.foundation.text.BasicText(
                                    if (lang == "he" || rtl) "חיפוש…" else "Search…",
                                    style = TextStyle(color = Color(0xFF888888), fontSize = 14.sp),
                                )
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
                                            OpenMeteo.geocode(query, lang)
                                        }
                                    val hit = hits.firstOrNull() ?: return@launch
                                    onPins(pins + hit)
                                    scale = 1.2f
                                }
                            }
                            .background(Color(0xFF2A5A3A))
                            .padding(horizontal = 12.dp, vertical = 8.dp),
                    ) {
                        androidx.compose.foundation.text.BasicText(
                            "Go",
                            style = TextStyle(color = Color.White, fontSize = 13.sp),
                        )
                    }
                }
            }
            Box(
                Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .background(Color(0xFFDCE6DF))
                    .pointerInput(Unit) {
                        detectTransformGestures { _, pan, zoom, _ ->
                            scale = (scale * zoom).coerceIn(0.5f, 4f)
                            offsetX += pan.x
                            offsetY += pan.y
                        }
                    }
                    .graphicsLayer {
                        scaleX = scale
                        scaleY = scale
                        translationX = offsetX
                        translationY = offsetY
                    }
                    .padding(16.dp),
            ) {
                LazyColumn {
                    items(pins) { p ->
                        androidx.compose.foundation.text.BasicText(
                            "📍 ${p.label.ifBlank { "${p.lat}, ${p.lon}" }}",
                            modifier = Modifier.padding(vertical = 6.dp),
                            style = TextStyle(fontSize = 14.sp),
                        )
                    }
                }
            }
            androidx.compose.foundation.text.BasicText(
                "© OpenStreetMap · Open-Meteo geocoding",
                modifier = Modifier.padding(8.dp),
                style = TextStyle(color = Color(0xFFAAAAAA), fontSize = 11.sp),
            )
        }
    }
}
