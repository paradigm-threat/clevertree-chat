# Clevertree Android room AAR

Embeddable **IRC + SI** chat room for host apps (Clevertree Chat APK and third-party embeds). Same rich UI as the web room ([`fronts/room`](../fronts/room/)): attach/record, video/audio playback, protective covers, SI panel.

Android loads `live.html` with `shell=android` so the room stays in **vertical stack** and hides in-page dock/maximize controls (the WebView is the shell).

Standalone app: [`android-app.md`](./android-app.md) (`:clevertree-app`).

## Artifact

| Coordinate | Value |
|---|---|
| Group | `chat.clevertree` |
| Artifact | `clevertree-room` |
| Default version | `0.1.0` |
| GitHub Packages | `https://maven.pkg.github.com/paradigm-threat/clevertree-chat` |

Build locally (after room UI changes, sync assets first so the AAR WebView picks up Settings / DM / search):

```bash
# fronts/room is the SoT — Gradle copies into the AAR; re-assemble after room edits
cd android
./gradlew :clevertree-room:assembleRelease :clevertree-room:test
./gradlew :clevertree-room:publishToMavenLocal
# Host APK (if using :clevertree-app): rebuild the APK after the AAR changes
```

CI publishes to GitHub Packages on pushes to `main` (and version tags).

## Consume (Gradle)

```kotlin
// settings.gradle.kts — repositories
maven {
    url = uri("https://maven.pkg.github.com/paradigm-threat/clevertree-chat")
    credentials {
        username = providers.gradleProperty("gpr.user").orElse(providers.environmentVariable("GITHUB_ACTOR")).get()
        password = providers.gradleProperty("gpr.key").orElse(providers.environmentVariable("GITHUB_TOKEN")).get()
    }
}
mavenLocal() // optional: after publishToMavenLocal

// app/build.gradle.kts
implementation("chat.clevertree:clevertree-room:0.1.0")
```

Sibling checkout (optional composite, no Packages needed):

```kotlin
val clevertreeAndroid = file("../../../clevertree-chat/android")
if (clevertreeAndroid.resolve("settings.gradle.kts").exists()) {
    includeBuild(clevertreeAndroid) {
        dependencySubstitution {
            substitute(module("chat.clevertree:clevertree-room"))
                .using(project(":clevertree-room"))
        }
    }
}
```

## Compose usage

```kotlin
ClevertreeRoom(
    config = ClevertreeRoomConfig(
        apiBase = "https://intake.myproblem.app",
        channel = "#ga-general",
        title = "MyProblem",
    ),
    modifier = Modifier.fillMaxSize(),
)
```

Native maps/weather (no WebView): `chat.clevertree.geo.MapView` / `WeatherView` — see [`docs/maps.md`](./maps.md) and [`docs/weather.md`](./weather.md).

LAN **Watch together** (URL + playhead sync, not screen cast): `ClevertreeLan` UDP multicast bridged as `AndroidRoom.lan*` → [`docs/watch-together.md`](./watch-together.md). Declare `CHANGE_WIFI_MULTICAST_STATE` on the host.

**Network library** (SMB + DLNA browse/play): Settings → Advanced → Network library; `AndroidRoom.networkCall` → [`docs/network-library.md`](./network-library.md).

**Native video** (libVLC cinema): Settings → Advanced → Video player (`native` default on Android). Bridge `AndroidRoom.player*`; license/ABI notes → [`docs/android-libvlc.md`](./android-libvlc.md).

The library loads bundled [`fronts/room/live.html`](../fronts/room/live.html) via `WebViewAssetLoader` (`https://appassets.androidplatform.net/assets/...`) so UI version matches the AAR. Mic/camera permissions and file attach are handled inside the composable; declare `CAMERA`, `RECORD_AUDIO`, and `INTERNET` on the host.

## Live embed (web)

Production shell (no demo seeds): [`fronts/room/live.html`](../fronts/room/live.html)?`channel`&`api`&`title`&`collection`&`topic`&`theme`&`ai`.
