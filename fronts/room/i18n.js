/**
 * Clevertree room i18n — language packs under ./i18n/{code}.json
 *
 * Future languages: add i18n/{code}.json + entry in i18n/index.json, sync assets.
 * No platform rewiring required.
 */
(function (root, factory) {
  var builtins = null;
  if (typeof module === "object" && module.exports) {
    try {
      builtins = {
        index: require("./i18n/index.json"),
        en: require("./i18n/en.json"),
        he: require("./i18n/he.json"),
      };
    } catch (e) {
      builtins = null;
    }
    module.exports = factory(root, builtins);
  } else {
    root.ClevertreeI18n = factory(root, null);
  }
})(typeof self !== "undefined" ? self : this, function (root, builtins) {
  "use strict";

/* <embedded-packs> */
  var EMBEDDED_PACKS = {
  "index": [
    {
      "code": "en",
      "dir": "ltr",
      "name": "English"
    },
    {
      "code": "he",
      "dir": "rtl",
      "name": "עברית"
    }
  ],
  "en": {
    "meta": {
      "lang": "en",
      "dir": "ltr",
      "name": "English"
    },
    "room.publicTitle": "Public room",
    "room.menu": "Room menu",
    "room.closeMenu": "Close menu",
    "room.openMenu": "Open menu",
    "room.connecting": "Connecting…",
    "room.switching": "Switching…",
    "room.connected": "IRC connected",
    "room.reconnecting": "Reconnecting…",
    "room.offline": "Offline",
    "room.offlineDemo": "Offline (demo)",
    "room.chatHidden": "Chat hidden",
    "room.mirrorCurrent": "Mirror current",
    "room.mirrorN": "mirror {n}",
    "room.noMirror": "no mirror",
    "room.wsError": "ws error",
    "room.loading": "Loading…",
    "room.loadFailed": "Couldn't load details.",
    "room.close": "Close",
    "room.aiTag": "ROOM AI",
    "room.anon": "anon",
    "room.expandReply": "Expand full reply",
    "room.soundOn": "Sound on",
    "room.sharedImage": "Shared image",
    "room.revealImage": "Show image after AI review",
    "room.revealVideo": "Show video after AI review",
    "room.mediaHidden": "Hidden — not cleared for this channel",
    "room.mediaCovered": "Covered until AI review — click to peek",
    "room.mediaCoveredMuted": "Covered until AI review — click to peek (muted)",
    "room.filePdf": "PDF",
    "room.fileText": "Text file",
    "room.fileGeneric": "File",
    "room.sending": "Sending",
    "room.notDelivered": "Not delivered",
    "room.deliveredIn": "Delivered in {sec}",
    "layout.label": "Layout",
    "layout.mode": "Layout mode",
    "layout.modes": "Layout modes",
    "layout.chat": "Chat log",
    "layout.si": "SI Panel",
    "layout.split": "Split",
    "theme.label": "Theme",
    "theme.toggle": "Toggle room theme",
    "theme.toLight": "Switch room to light theme",
    "theme.toDark": "Switch room to dark theme",
    "lang.label": "Language",
    "lang.default": "Default",
    "lang.selectAria": "Chat room language",
    "lang.switchShort": "Language: {name}",
    "trans.originalAria": "Original message",
    "trans.good": "Good translation",
    "trans.improve": "Translation could be improved",
    "trans.limitReached": "Feedback limit reached (5 max)",
    "trans.translate": "Translate",
    "trans.pending": "Translating…",
    "trans.retry": "Retry translate",
    "trans.showOriginal": "Show original",
    "trans.showTranslation": "Show translation",
    "menu.translate": "Translation",
    "menu.autoTranslate": "Auto-translate visible lines",
    "menu.autoTranslateHint": "Only requests translation for lines in view (max 3 at a time). Scroll to cover older history.",
    "menu.watchTogether": "Watch together (LAN)",
    "menu.watchLan": "LAN broadcast / listen",
    "menu.watchLanHint": "Discover nearby Clevertree apps sharing a video (on by default).",
    "menu.watchNotify": "Notifications",
    "menu.watchNotifyHint": "Show when someone nearby starts Watch together.",
    "menu.watchAuto": "Auto-connect",
    "menu.watchAutoHint": "Automatically join a new LAN broadcast (off by default).",
    "menu.watchFs": "Remote fullscreen",
    "menu.watchFsEnter": "Auto enter",
    "menu.watchFsMirror": "Enter & exit",
    "menu.watchFsOff": "Off",
    "menu.watchFsHint": "Auto enter (default): remotes go fullscreen when joining or when the host does. Enter & exit also follows host exit. Off keeps your view.",
    "menu.networkLibrary": "Network library",
    "menu.networkLibraryHint": "Browse SMB shares or DLNA media servers on your LAN. Available in the Clevertree app.",
    "menu.networkBrowseSmb": "Browse SMB…",
    "menu.networkBrowseDlna": "Browse DLNA…",
    "nick.label": "Name",
    "nick.prefix": "Nick:",
    "nick.locked": "Locked",
    "nick.change": "Change name",
    "nick.placeholder": "Your name",
    "nick.composerPlaceholder": "Your name (optional)",
    "nick.composerLabel": "Display name",
    "nick.guestHint": "You can post under any name. No account required.",
    "nick.enterFirst": "Enter a nick first.",
    "nick.lockedByOther": "That nick is locked by someone else.",
    "nick.saveFailed": "Could not save nick.",
    "nick.saved": "Nick saved.",
    "nick.filedSuffix": "Nick filed as {nick} (suffix).",
    "nick.unreachable": "Could not reach server to save nick.",
    "nick.reservedEyebrow": "Reserved nick",
    "nick.reservedTitle": "Password required",
    "nick.reservedTitleRetry": "Password incorrect",
    "nick.reservedBody": "“{nick}” is a reserved name. Enter the NickServ / admin passphrase to unlock it. Soft-claim without a password is not allowed.",
    "nick.reservedPassword": "Passphrase",
    "nick.reservedPasswordRequired": "Enter the passphrase to continue.",
    "nick.reservedSavePassword": "Remember this device with a passkey",
    "nick.rememberNeedsPasskey": "Passkeys unavailable here — enter passphrase each session (password is never saved).",
    "nick.rememberBinding": "Saving a passkey on this device (password is never stored)…",
    "nick.rememberBindOk": "Passkey saved — this device will unlock next time.",
    "nick.rememberBindFailed": "Unlocked — passkey not saved: {reason}. Enter passphrase next time. See clevertree.chat/setup",
    "nick.rememberUnsupportedOrigin": "Unlocked — passkey can't be created in this browser shell. Open https://clevertree.chat to save one (password is never stored).",
    "nick.showPassphrase": "Show passphrase",
    "nick.hidePassphrase": "Hide passphrase",
    "nick.reservedUnlock": "Unlock",
    "nick.reservedCancel": "Cancel",
    "nick.reservedRequired": "“{nick}” needs a passphrase before you can use it.",
    "nick.reservedUnlocking": "Unlocking {nick}…",
    "nick.reservedCancelled": "Reserved nick unlock cancelled.",
    "nick.reservedBadPassphrase": "Wrong passphrase. Try again.",
    "nick.reservedUnlocked": "Unlocked as {nick}.",
    "nick.connConnected": "IRC connected",
    "nick.connPending": "Connecting to IRC…",
    "nick.connOffline": "IRC offline",
    "nick.connAuthNeeded": "Finish login to use this nick",
    "nick.actionRetry": "Retry",
    "nick.actionFinishLogin": "Finish login",
    "menu.advanced": "Advanced",
    "menu.confirmations": "Confirmations",
    "menu.affirmSkip": "Skip ownership / content confirmations (this device)",
    "menu.affirmHint": "Turning this off restores the confirmations before movies and other covered content play.",
    "menu.publicNoticeSkip": "Don't show public-room warnings (this device)",
    "menu.publicNoticeHint": "Hides the composer privacy banner and the “Post publicly” confirm. Turn off to see them again.",
    "menu.identity": "Identity security",
    "menu.identityHint": "Free to chat under any name. First post registers that nick on IRC. A passkey can lock it; NickServ/SASL follows when locked.",
    "menu.passkeyRegister": "Register passkey",
    "menu.passkeyLogin": "Sign in with passkey",
    "menu.passphraseLabel": "Nick passphrase (optional)",
    "menu.passphrasePlaceholder": "Set or reclaim",
    "menu.passphraseLock": "Lock with passphrase",
    "menu.passphraseReclaim": "Reclaim nick",
    "menu.passphraseChangeHint": "Already locked? Change the passphrase here (admin nick also updates NickServ on the server).",
    "menu.passphraseCurrentLabel": "Current passphrase",
    "menu.passphraseCurrentPlaceholder": "Current",
    "menu.passphraseNewLabel": "New passphrase",
    "menu.passphraseNewPlaceholder": "At least 8 characters",
    "menu.passphraseConfirmLabel": "Confirm new passphrase",
    "menu.passphraseConfirmPlaceholder": "Repeat new passphrase",
    "menu.passphraseChange": "Change passphrase",
    "menu.passphraseChangeRequired": "Current and new passphrase required.",
    "menu.passphraseChangeMismatch": "New passphrase and confirmation do not match.",
    "menu.passphraseChangeTooShort": "New passphrase must be at least 8 characters.",
    "menu.passphraseChangeUnchanged": "New passphrase must differ from the current one.",
    "menu.passphraseChangeWorking": "Changing passphrase…",
    "menu.passphraseChangeOk": "Passphrase updated.",
    "menu.passphraseChangeFailed": "Could not change passphrase.",
    "menu.passphraseChangeNickservFailed": "Host accepted the check, but NickServ password change failed. Try again.",
    "menu.posts": "Posts",
    "menu.coalesceAria": "How successive posts appear",
    "menu.coalesceNormal": "Normal (each line separate)",
    "menu.coalesceCombined": "Combined (one section, keep lines)",
    "menu.coalesceParagraph": "Combined paragraph",
    "menu.coalesceGap": "Gap (minutes)",
    "menu.coalesceHint": "Visual only — server history stays untouched. Gap applies when combining.",
    "menu.enterReverse": "Shift+Enter sends (Enter for new line)",
    "menu.enterReverseHint": "Default is Enter to send, Shift+Enter for a new line. Turn this on to reverse that.",
    "menu.orientation": "Orientation",
    "menu.orientationAria": "Board orientation",
    "menu.orientLeft": "Left",
    "menu.orientRight": "Right",
    "menu.orientHint": "Menu + SI share a side; chat log and draft stack on the opposite side.",
    "menu.playerBackend": "Video player",
    "menu.playerNative": "Native",
    "menu.playerWebview": "WebView",
    "menu.playerExternal": "External",
    "menu.playerBackendHint": "Native (default in the app) uses libVLC in-process. WebView uses HTML5 video. External hands off to another app.",
    "menu.videoScale": "Picture size",
    "menu.videoScaleFit": "Fit (full)",
    "menu.videoScaleFill": "Fill (crop)",
    "menu.videoScaleHint": "Fit shows the whole frame (letterbox). Fill crops edges to enlarge the picture on non-wide screens. Zoom / Blue on the remote also cycles while watching.",
    "menu.spu": "Subtitles",
    "menu.spuOff": "Off",
    "menu.spuHint": "Cycles Off and available subtitle tracks while native cinema is playing. Captions / Green / Info on the remote also cycle.",
    "menu.externalPlayer": "External player",
    "menu.externalPlayerReset": "Reset external player choice",
    "menu.externalPlayerHint": "Asks again which player to use for videos the browser cannot play.",
    "menu.extension": "Browser extension",
    "menu.extensionOpen": "Open Clevertree extension",
    "menu.extensionHint": "Optional companion side panel. Does not hide this in-page room.",
    "menu.about": "About",
    "menu.getExtension": "Get the extension",
    "menu.devBrief": "Dev brief",
    "menu.forest": "Forest manifesto",
    "menu.extensionId": "Extension id: {id}",
    "menu.passkeyRegisterFailed": "Could not register passkey.",
    "menu.passphraseFailed": "Could not set passphrase.",
    "menu.siContext": "SI context",
    "menu.siContextHint": "How channel context is built for Groq / Bedrock (investigate, translate, media review). Public on this mesh; hidden only for premium-private channels.",
    "menu.siContextRefresh": "Refresh calls",
    "menu.siContextPreviewInvestigate": "Preview investigate",
    "menu.siContextPreviewTranslate": "Preview translate",
    "menu.siContextEmpty": "No provider calls recorded for this channel yet.",
    "menu.siContextPrivate": "Provider context is hidden for this private channel.",
    "menu.siContextLoading": "Loading…",
    "menu.siContextFailed": "Could not load provider context.",
    "menu.siContextRecipe": "Recipe",
    "menu.siContextRequest": "Request",
    "menu.siContextResponse": "Response",
    "menu.siContextCloseDetail": "Close detail",
    "si.browse": "Browse",
    "log.attrActive": "This topic / page",
    "log.attrAll": "All on channel",
    "log.attrUntagged": "Untagged only",
    "si.panel": "SI Panel",
    "si.tabs": "Findings tabs",
    "si.closeTabs": "Close all tabs",
    "si.resize": "Resize SI Panel",
    "si.share": "Share link",
    "si.fullscreen": "Full screen",
    "si.enterFullscreen": "Enter full screen",
    "si.exitFullscreen": "Exit full screen",
    "networker.label": "Networker",
    "networker.disabled": "Networker mode disabled. Site not recognized as a social network.",
    "rail.chat": "Chat",
    "rail.siPanel": "SI Panel",
    "rail.hideChat": "Chat",
    "rail.showChat": "Chat",
    "rail.hideSi": "SI Panel",
    "rail.showSi": "SI Panel",
    "header.more": "More",
    "launcher.dockMenu": "Dock position",
    "chat.channels": "List channels",
    "chat.channelMenu": "IRC channels",
    "chat.searchLog": "Search log…",
    "chat.searchAria": "Search chat history",
    "chat.filterAttr": "Filter by topic",
    "chat.filterMenu": "Filter & search",
    "chat.filterMenuAria": "Filter and search chat log",
    "chat.filterSearchActive": "Search: {q}",
    "chat.history": "Public IRC channel messages",
    "chat.searchChannels": "Search channels",
    "chat.searchChannelsAria": "Search channels",
    "chat.searchChannelsTitle": "Search channels",
    "chat.searchChannelsHint": "Find public channels on this chat host.",
    "chat.searchChannelsPlaceholder": "Type a name or #channel…",
    "chat.searchChannelsEmpty": "No channels match.",
    "chat.searchChannelsLoading": "Loading channels…",
    "chat.searchChannelsJoin": "Join",
    "chat.searchChannelsClose": "Close",
    "composer.privacy": "This is a public conversation. Please do not share addresses, phone numbers, payment details or other sensitive information.",
    "composer.privacyDismiss": "Dismiss privacy notice",
    "composer.draftAria": "Message to public room",
    "composer.placeholder.generic": "What do you need help with?",
    "composer.placeholder.flashback": "Where can I find a movie… · What do you recommend to watch… · I'd like to request a fan edit of a movie… · I'd like to submit a fan edit I made… · Please change the SI panel to show…",
    "composer.placeholder.flashbackShort": "Ask for a film…",
    "composer.attach": "Attach file",
    "composer.recordAudio": "Record audio",
    "composer.recordVideo": "Record video",
    "composer.stopRecord": "Stop recording",
    "composer.send": "Send",
    "launcher.chat": "Chat",
    "launcher.open": "Open Clevertree Chat",
    "launcher.close": "Close chat",
    "launcher.dockTitle": "Clevertree Chat",
    "launcher.dockAria": "Public help chat",
    "launcher.fullscreen": "Fullscreen",
    "launcher.dockLeft": "Dock left",
    "launcher.dockRight": "Dock right",
    "launcher.dockBottom": "Dock bottom",
    "launcher.dockTop": "Dock top",
    "media.openExternally": "Open externally",
    "media.openExternallyMenu": "Open externally ▾",
    "media.playbackFailed": "Playback failed in your browser",
    "media.autoplayBlocked": "Your browser blocked autoplay — tap Play.",
    "media.play": "▶ Play",
    "media.pause": "⏸ Pause",
    "media.resume": "▶ Resume",
    "media.tapToPlay": "▶ Tap to play",
    "carousel.empty": "Nothing here yet.",
    "carousel.loadError": "Couldn't load the list.",
    "media.subtitles": "Subtitles",
    "media.copyLink": "Copy link",
    "media.getVlc": "Get VLC / Setup",
    "media.alwaysOpen": "Always open this way next time",
    "affirm.movieTitleAlt": "Confirm ownership",
    "affirm.movieBodyAlt": "Confirm you own a legal copy of the original film before you play this edit.",
    "affirm.movieLabelAlt": "I own a legal copy of the original film",
    "affirm.movieTvConfirm": "I own it, continue",
    "affirm.movieTvNote": "Saved for all movies on this device. Change in Settings.",
    "affirm.photoTitleAlt": "Confirm to view",
    "affirm.photoLabelAlt": "I want to view these photos",
    "affirm.photoTvConfirm": "Show photos",
    "affirm.photoTvNote": "Saved for all photos on this device. Change in Settings.",
    "affirm.defaultBodyAlt": "Confirm to continue.",
    "affirm.defaultTvConfirm": "Confirm and continue",
    "affirm.defaultTvNote": "Saved for everything on this device. Change in Settings.",
    "media.previous": "Previous",
    "media.next": "Next",
    "media.volume": "Volume",
    "media.playStream": "Play stream",
    "media.resolving": "Resolving…",
    "media.failed": "Failed",
    "media.playing": "Playing",
    "affirm.movieTitle": "Before you play",
    "affirm.movieBody": "Confirm you have the rights to watch this, or that it is freely shared.",
    "affirm.movieLabel": "I confirm I may watch this",
    "affirm.photoTitle": "Before you view",
    "affirm.photoBody": "These photos stay hidden until you confirm you want to view them.",
    "affirm.photoLabel": "I confirm I want to view these",
    "affirm.defaultTitle": "Please confirm",
    "affirm.defaultBody": "Please confirm before continuing.",
    "affirm.defaultLabel": "I confirm",
    "affirm.ok": "OK",
    "affirm.continue": "Continue",
    "affirm.tvConfirm": "Continue",
    "channels.network": "Network",
    "channels.site": "This site",
    "channels.custom": "Your channels",
    "channels.add": "Add a channel",
    "channels.addName": "Channel",
    "channels.addServerToggle": "Different server",
    "channels.addServer": "Server URL",
    "channels.addServerHint": "Leave empty to use Clevertree (api.clevertree.chat).",
    "channels.addCancel": "Cancel",
    "channels.addSubmit": "Add",
    "channels.addInvalidName": "Use letters, numbers, - or _ (up to 49 characters), e.g. #my-channel.",
    "channels.addInvalidServer": "Enter a server address like https://chat.example.org.",
    "channels.remove": "Remove channel",
    "tracked.label": "Problems",
    "tracked.aria": "Tracked problems",
    "channels.none": "No matching channels",
    "menu.server": "Chat server",
    "menu.serverHint": "Clevertree chat host for this room (relay network). Channels and people search use this server.",
    "menu.serverUrl": "Server URL",
    "menu.serverSave": "Connect",
    "menu.serverInvalid": "Enter a URL like https://api.clevertree.chat",
    "menu.serverSaved": "Server updated",
    "menu.notifications": "Notifications",
    "menu.notificationsHint": "Local alerts while this app is connected (not always-on push). Opt in per channel or Direct message.",
    "menu.notificationsEnable": "Enable alerts",
    "menu.notificationsChannels": "Alert for",
    "menu.notificationsSelectAll": "Select all",
    "menu.notificationsClearAll": "Clear all",
    "menu.notificationsEmpty": "No channels yet. Add channels or Direct messages first.",
    "menu.notificationsOsDenied": "Notification permission denied in system settings.",
    "channels.addOnServerHint": "Adds a channel on the selected server.",
    "channels.addServerSelect": "Server",
    "channels.addServerNew": "Add new server…",
    "channels.addServerLabel": "Label (optional)",
    "channels.addServerUrl": "Server URL",
    "channels.home": "Clevertree (Home)",
    "channels.externalBadge": "External",
    "channels.direct": "Direct messages",
    "si.noRepo": "No repo for this channel",
    "si.noRepoHint": "This server or channel has no associated tip repository. The SI panel stays empty until one is linked.",
    "chat.searchTitle": "Search channels & people",
    "chat.searchHint": "Pick a server, then search channels or people (and files on Soulseek).",
    "chat.searchServer": "Server",
    "chat.searchChannelsTab": "Channels",
    "chat.searchPeopleTab": "People",
    "chat.searchFilesTab": "Files",
    "chat.searchPeoplePlaceholder": "Nick to find…",
    "chat.searchFilesPlaceholder": "File or artist…",
    "chat.searchLoading": "Searching…",
    "chat.searchEmpty": "No matches on this server.",
    "chat.searchEmptyDirectHint": "Nobody visible online for that nick — you can still open a Direct.",
    "chat.searchOpenDirect": "Open Direct",
    "chat.searchAuthTitle": "Sign in to this server",
    "chat.searchAuthUser": "Username",
    "chat.searchAuthPass": "Password",
    "chat.searchAuthSubmit": "Sign in",
    "chat.searchAuthHint": "Authentication is required before listing rooms on this network.",
    "chat.searchAuthFailed": "Could not sign in. Check username and password.",
    "chat.searchAuthNeeded": "Sign in to search this server."
  },
  "he": {
    "meta": {
      "lang": "he",
      "dir": "rtl",
      "name": "עברית"
    },
    "room.publicTitle": "חדר ציבורי",
    "room.menu": "תפריט החדר",
    "room.closeMenu": "סגור תפריט",
    "room.openMenu": "פתח תפריט",
    "room.connecting": "מתחבר…",
    "room.switching": "מחליף…",
    "room.connected": "מחובר ל־IRC",
    "room.reconnecting": "מתחבר מחדש…",
    "room.offline": "לא מחובר",
    "room.offlineDemo": "לא מחובר (הדגמה)",
    "room.chatHidden": "הצ׳אט מוסתר",
    "room.mirrorCurrent": "מראה נוכחי",
    "room.mirrorN": "מראה {n}",
    "room.noMirror": "אין מראה",
    "room.wsError": "שגיאת חיבור",
    "room.loading": "טוען…",
    "room.loadFailed": "לא ניתן לטעון פרטים.",
    "room.close": "סגור",
    "room.aiTag": "בינה בחדר",
    "room.anon": "אורח",
    "room.expandReply": "הרחב תשובה מלאה",
    "room.soundOn": "הפעל קול",
    "room.sharedImage": "תמונה משותפת",
    "room.revealImage": "הצג תמונה אחרי בדיקת בינה",
    "room.revealVideo": "הצג וידאו אחרי בדיקת בינה",
    "room.mediaHidden": "מוסתר — לא אושר לערוץ זה",
    "room.mediaCovered": "מכוסה עד בדיקת בינה — לחצו לצפייה",
    "room.mediaCoveredMuted": "מכוסה עד בדיקת בינה — לחצו לצפייה (מושתק)",
    "room.filePdf": "PDF",
    "room.fileText": "קובץ טקסט",
    "room.fileGeneric": "קובץ",
    "room.sending": "שולח",
    "room.notDelivered": "לא נמסר",
    "room.deliveredIn": "נמסר תוך {sec}",
    "layout.label": "פריסה",
    "layout.mode": "מצב פריסה",
    "layout.modes": "מצבי פריסה",
    "layout.chat": "יומן צ׳אט",
    "layout.si": "לוח SI",
    "layout.split": "מפוצל",
    "theme.label": "ערכת נושא",
    "theme.toggle": "החלף ערכת נושא",
    "theme.toLight": "עבור לערכת נושא בהירה",
    "theme.toDark": "עבור לערכת נושא כהה",
    "lang.label": "שפה",
    "lang.default": "ברירת מחדל",
    "lang.selectAria": "שפת חדר הצ׳אט",
    "lang.switchShort": "שפה: {name}",
    "trans.translate": "תרגם",
    "trans.pending": "מתרגם…",
    "trans.retry": "נסה שוב לתרגם",
    "trans.showOriginal": "הצג מקור",
    "trans.showTranslation": "הצג תרגום",
    "menu.translate": "תרגום",
    "menu.autoTranslate": "תרגום אוטומטי לשורות גלויות",
    "menu.autoTranslateHint": "מבקש תרגום רק לשורות שבתצוגה (עד 3 במקביל). גללו להיסטוריה ישנה יותר.",
    "menu.watchTogether": "צפייה משותפת (רשת מקומית)",
    "menu.watchLan": "שידור / האזנה ברשת המקומית",
    "menu.watchLanHint": "גילוי אפליקציות Clevertree קרובות שמשתפות וידאו (ברירת מחדל: פעיל).",
    "menu.watchNotify": "התראות",
    "menu.watchNotifyHint": "הצג כאשר מישהו בקרבת מקום מתחיל צפייה משותפת.",
    "menu.watchAuto": "התחברות אוטומטית",
    "menu.watchAutoHint": "הצטרף אוטומטית לשידור LAN חדש (ברירת מחדל: כבוי).",
    "menu.watchFs": "מסך מלא במכשירים מרוחקים",
    "menu.watchFsEnter": "כניסה אוטומטית",
    "menu.watchFsMirror": "כניסה ויציאה",
    "menu.watchFsOff": "כבוי",
    "menu.watchFsHint": "כניסה אוטומטית (ברירת מחדל): מכשירים מרוחקים עוברים למסך מלא בהצטרפות או כשהמארח עושה זאת. כניסה ויציאה עוקבים גם אחרי יציאת המארח. כבוי משאיר את התצוגה שלך.",
    "menu.networkLibrary": "ספריית רשת",
    "menu.networkLibraryHint": "עיון בשיתופי SMB או שרתי DLNA ברשת המקומית. זמין באפליקציית Clevertree.",
    "menu.networkBrowseSmb": "עיון ב־SMB…",
    "menu.networkBrowseDlna": "עיון ב־DLNA…",
    "trans.originalAria": "הודעה מקורית",
    "trans.good": "תרגום טוב",
    "trans.improve": "התרגום דורש שיפור",
    "trans.limitReached": "הגעת למגבלת המשוב (עד 5)",
    "nick.label": "שם",
    "nick.prefix": "כינוי:",
    "nick.locked": "נעול",
    "nick.change": "שנה שם",
    "nick.placeholder": "השם שלך",
    "nick.composerPlaceholder": "השם שלך (רשות)",
    "nick.composerLabel": "שם תצוגה",
    "nick.guestHint": "אפשר לפרסם בכל שם. אין צורך בחשבון.",
    "nick.enterFirst": "נא להזין כינוי תחילה.",
    "nick.lockedByOther": "הכינוי הזה נעול בידי מישהו אחר.",
    "nick.saveFailed": "לא ניתן לשמור את הכינוי.",
    "nick.saved": "הכינוי נשמר.",
    "nick.filedSuffix": "הכינוי נרשם כ־{nick} (סיומת).",
    "nick.unreachable": "לא ניתן להתחבר לשרת לשמירת הכינוי.",
    "nick.reservedEyebrow": "כינוי שמור",
    "nick.reservedTitle": "נדרשת סיסמה",
    "nick.reservedTitleRetry": "סיסמה שגויה",
    "nick.reservedBody": "«{nick}» הוא כינוי שמור. הזינו את סיסמת NickServ / המנהל כדי לפתוח אותו. אין soft-claim בלי סיסמה.",
    "nick.reservedPassword": "סיסמה",
    "nick.reservedPasswordRequired": "הזינו סיסמה כדי להמשיך.",
    "nick.reservedSavePassword": "זכור את המכשיר הזה עם מפתח גישה",
    "nick.rememberNeedsPasskey": "מפתחות גישה אינם זמינים כאן — יש להזין סיסמה בכל הפעלה (הסיסמה לא נשמרת).",
    "nick.rememberBinding": "שומרים מפתח גישה במכשיר זה (הסיסמה לא נשמרת)…",
    "nick.rememberBindOk": "מפתח הגישה נשמר — המכשיר ייפתח בפעם הבאה.",
    "nick.rememberBindFailed": "נפתח — מפתח הגישה לא נשמר: {reason}. בפעם הבאה הזינו סיסמה. ראו clevertree.chat/setup",
    "nick.rememberUnsupportedOrigin": "נפתח — לא ניתן ליצור מפתח גישה במעטפת דפדפן זו. פתחו https://clevertree.chat כדי לשמור (הסיסמה לא נשמרת).",
    "nick.showPassphrase": "הצג סיסמה",
    "nick.hidePassphrase": "הסתר סיסמה",
    "nick.reservedUnlock": "פתיחה",
    "nick.reservedCancel": "ביטול",
    "nick.reservedRequired": "«{nick}» דורש סיסמה לפני השימוש.",
    "nick.reservedUnlocking": "פותחים את {nick}…",
    "nick.reservedCancelled": "פתיחת הכינוי השמור בוטלה.",
    "nick.reservedBadPassphrase": "סיסמה שגויה. נסו שוב.",
    "nick.reservedUnlocked": "נפתח כ־{nick}.",
    "nick.connConnected": "מחובר ל־IRC",
    "nick.connPending": "מתחבר ל־IRC…",
    "nick.connOffline": "IRC לא מחובר",
    "nick.connAuthNeeded": "השלימו התחברות לכינוי זה",
    "nick.actionRetry": "נסה שוב",
    "nick.actionFinishLogin": "השלם התחברות",
    "menu.advanced": "מתקדם",
    "menu.confirmations": "אישורים",
    "menu.affirmSkip": "דלג על אישורי בעלות / תוכן (במכשיר זה)",
    "menu.affirmHint": "כיבוי האפשרות יחזיר את האישורים לפני הפעלת סרטים ותוכן מוגן אחר.",
    "menu.publicNoticeSkip": "אל תציג אזהרות חדר ציבורי (במכשיר זה)",
    "menu.publicNoticeHint": "מסתיר את באנר הפרטיות במקליד ואת אישור ״פרסם בציבור״. כבו כדי להציג שוב.",
    "menu.identity": "אבטחת זהות",
    "menu.identityHint": "אפשר לדבר בכל שם. פוסט ראשון רושם את הכינוי ב־IRC. מפתח גישה יכול לנעול אותו.",
    "menu.passkeyRegister": "רישום מפתח גישה",
    "menu.passkeyLogin": "התחברות עם מפתח גישה",
    "menu.passphraseLabel": "סיסמת כינוי (רשות)",
    "menu.passphrasePlaceholder": "הגדר או שחזר",
    "menu.passphraseLock": "נעל עם סיסמה",
    "menu.passphraseReclaim": "שחזר כינוי",
    "menu.passphraseChangeHint": "כבר נעול? שנו כאן את הסיסמה (לכינוי מנהל גם מתעדכן NickServ בשרת).",
    "menu.passphraseCurrentLabel": "סיסמה נוכחית",
    "menu.passphraseCurrentPlaceholder": "נוכחית",
    "menu.passphraseNewLabel": "סיסמה חדשה",
    "menu.passphraseNewPlaceholder": "לפחות 8 תווים",
    "menu.passphraseConfirmLabel": "אימות סיסמה חדשה",
    "menu.passphraseConfirmPlaceholder": "חזרו על הסיסמה החדשה",
    "menu.passphraseChange": "שנו סיסמה",
    "menu.passphraseChangeRequired": "נדרשות סיסמה נוכחית וחדשה.",
    "menu.passphraseChangeMismatch": "הסיסמה החדשה ואימותה אינם תואמים.",
    "menu.passphraseChangeTooShort": "הסיסמה החדשה חייבת להיות באורך 8 תווים לפחות.",
    "menu.passphraseChangeUnchanged": "הסיסמה החדשה חייבת להיות שונה מהנוכחית.",
    "menu.passphraseChangeWorking": "מעדכנים סיסמה…",
    "menu.passphraseChangeOk": "הסיסמה עודכנה.",
    "menu.passphraseChangeFailed": "לא ניתן לשנות את הסיסמה.",
    "menu.passphraseChangeNickservFailed": "הבדיקה עברה, אך עדכון NickServ נכשל. נסו שוב.",
    "menu.posts": "הודעות",
    "menu.coalesceAria": "איך הודעות רצופות מוצגות",
    "menu.coalesceNormal": "רגיל (כל שורה בנפרד)",
    "menu.coalesceCombined": "משולב (מקטע אחד, שומר שורות)",
    "menu.coalesceParagraph": "פסקה משולבת",
    "menu.coalesceGap": "רווח (דקות)",
    "menu.coalesceHint": "תצוגה בלבד — היסטוריית השרת לא משתנה. הרווח חל באיחוד.",
    "menu.enterReverse": "Shift+Enter שולח (Enter לשורה חדשה)",
    "menu.enterReverseHint": "ברירת המחדל: Enter שולח, Shift+Enter לשורה חדשה. הפעילו כדי להפוך.",
    "menu.orientation": "כיוון",
    "menu.orientationAria": "כיוון הלוח",
    "menu.orientLeft": "שמאל",
    "menu.orientRight": "ימין",
    "menu.orientHint": "התפריט וה־SI בצד אחד; יומן הצ׳אט והטיוטה בצד השני.",
    "menu.playerBackend": "נגן וידאו",
    "menu.playerNative": "מקורי",
    "menu.playerWebview": "WebView",
    "menu.playerExternal": "חיצוני",
    "menu.playerBackendHint": "מקורי (ברירת מחדל באפליקציה) משתמש ב־libVLC. WebView משתמש ב־HTML5. חיצוני מעביר לאפליקציה אחרת.",
    "menu.videoScale": "גודל תמונה",
    "menu.videoScaleFit": "התאמה (מלא)",
    "menu.videoScaleFill": "מילוי (חיתוך)",
    "menu.videoScaleHint": "התאמה מציגה את כל הפריים. מילוי חותך קצוות כדי להגדיל את התמונה במסכים שאינם רחבים. זום / כחול בשלט מחליפים גם תוך כדי צפייה.",
    "menu.spu": "כתוביות",
    "menu.spuOff": "כבוי",
    "menu.spuHint": "מחליף בין כבוי לרצועות כתוביות זמינות בנגן המקורי. כתוביות / ירוק / מידע בשלט גם מחליפים.",
    "menu.externalPlayer": "נגן חיצוני",
    "menu.externalPlayerReset": "אפס בחירת נגן חיצוני",
    "menu.externalPlayerHint": "ישאל שוב באיזה נגן להשתמש לווידאו שהדפדפן לא יכול לנגן.",
    "menu.extension": "תוסף דפדפן",
    "menu.extensionOpen": "פתח את תוסף Clevertree",
    "menu.extensionHint": "לוח צד אופציונלי. לא מסתיר את החדר בעמוד.",
    "menu.about": "אודות",
    "menu.getExtension": "התקנת התוסף",
    "menu.devBrief": "מדריך למפתחים",
    "menu.forest": "מניפסט היער",
    "menu.extensionId": "מזהה תוסף: {id}",
    "menu.passkeyRegisterFailed": "לא ניתן לרשום מפתח גישה.",
    "menu.passphraseFailed": "לא ניתן להגדיר סיסמה.",
    "menu.siContext": "הקשר SI",
    "menu.siContextHint": "איך נבנה הקשר הערוץ ל־Groq / Bedrock (חקירה, תרגום, סקירת מדיה). פתוח ברשת הציבורית; מוסתר רק בערוצים פרטיים בתשלום.",
    "menu.siContextRefresh": "רענון קריאות",
    "menu.siContextPreviewInvestigate": "תצוגה מקדימה — חקירה",
    "menu.siContextPreviewTranslate": "תצוגה מקדימה — תרגום",
    "menu.siContextEmpty": "עדיין אין קריאות ספק לערוץ זה.",
    "menu.siContextPrivate": "הקשר הספק מוסתר בערוץ פרטי זה.",
    "menu.siContextLoading": "טוען…",
    "menu.siContextFailed": "לא ניתן לטעון את הקשר הספק.",
    "menu.siContextRecipe": "מתכון",
    "menu.siContextRequest": "בקשה",
    "menu.siContextResponse": "תגובה",
    "menu.siContextCloseDetail": "סגור פירוט",
    "si.browse": "עיון",
    "log.attrActive": "הנושא / העמוד הזה",
    "log.attrAll": "כל הערוץ",
    "log.attrUntagged": "ללא תיוג בלבד",
    "si.panel": "לוח SI",
    "si.tabs": "לשוניות ממצאים",
    "si.closeTabs": "סגור את כל הלשוניות",
    "si.resize": "שנה גודל לוח SI",
    "si.share": "שתף קישור",
    "si.fullscreen": "מסך מלא",
    "si.enterFullscreen": "כניסה למסך מלא",
    "si.exitFullscreen": "יציאה ממסך מלא",
    "networker.label": "Networker",
    "networker.disabled": "מצב Networker כבוי. האתר לא מזוהה כרשת חברתית.",
    "rail.chat": "צ׳אט",
    "rail.siPanel": "לוח SI",
    "rail.hideChat": "צ׳אט",
    "rail.showChat": "צ׳אט",
    "rail.hideSi": "לוח SI",
    "rail.showSi": "לוח SI",
    "header.more": "עוד",
    "launcher.dockMenu": "מיקום עגינה",
    "chat.channels": "רשימת ערוצים",
    "chat.channelMenu": "ערוצי IRC",
    "chat.searchLog": "חיפוש ביומן…",
    "chat.searchAria": "חיפוש בהיסטוריית הצ׳אט",
    "chat.filterAttr": "סינון לפי נושא",
    "chat.filterMenu": "סינון וחיפוש",
    "chat.filterMenuAria": "סינון וחיפוש ביומן הצ׳אט",
    "chat.filterSearchActive": "חיפוש: {q}",
    "chat.history": "הודעות ערוץ IRC ציבורי",
    "chat.searchChannels": "חיפוש ערוצים",
    "chat.searchChannelsAria": "חיפוש ערוצים",
    "chat.searchChannelsTitle": "חיפוש ערוצים",
    "chat.searchChannelsHint": "מצאו ערוצים ציבוריים בשרת הצ׳אט הזה.",
    "chat.searchChannelsPlaceholder": "הקלידו שם או #ערוץ…",
    "chat.searchChannelsEmpty": "אין ערוצים תואמים.",
    "chat.searchChannelsLoading": "טוען ערוצים…",
    "chat.searchChannelsJoin": "הצטרף",
    "chat.searchChannelsClose": "סגור",
    "composer.privacy": "זו שיחה ציבורית. נא לא לשתף כתובות, מספרי טלפון, פרטי תשלום או מידע רגיש אחר.",
    "composer.privacyDismiss": "סגור הודעת פרטיות",
    "composer.draftAria": "הודעה לחדר הציבורי",
    "composer.placeholder.generic": "במה אפשר לעזור?",
    "composer.placeholder.flashback": "איפה אפשר למצוא סרט… · מה כדאי לראות… · אשמח לבקש עריכת מעריצים… · אשמח להגיש עריכת מעריצים שעשיתי… · אנא שנה את לוח ה־SI להצגת…",
    "composer.placeholder.flashbackShort": "בקשו סרט…",
    "composer.attach": "צרף קובץ",
    "composer.recordAudio": "הקלט שמע",
    "composer.recordVideo": "הקלט וידאו",
    "composer.stopRecord": "עצור הקלטה",
    "composer.send": "שלח",
    "launcher.chat": "צ׳אט",
    "launcher.open": "פתח את Clevertree Chat",
    "launcher.close": "סגור צ׳אט",
    "launcher.dockTitle": "Clevertree Chat",
    "launcher.dockAria": "צ׳אט עזרה ציבורי",
    "launcher.fullscreen": "מסך מלא",
    "launcher.dockLeft": "עגן לשמאל",
    "launcher.dockRight": "עגן לימין",
    "launcher.dockBottom": "עגן לתחתית",
    "launcher.dockTop": "עגן לראש",
    "media.openExternally": "פתח חיצונית",
    "media.openExternallyMenu": "פתח חיצונית ▾",
    "media.playbackFailed": "הניגון נכשל בדפדפן שלך",
    "media.autoplayBlocked": "הדפדפן חסם ניגון אוטומטי — הקישו על נגן.",
    "media.play": "▶ נגן",
    "media.pause": "⏸ השהה",
    "media.resume": "▶ המשך",
    "media.tapToPlay": "▶ הקישו לניגון",
    "carousel.empty": "אין כאן עדיין כלום.",
    "carousel.loadError": "לא הצלחנו לטעון את הרשימה.",
    "media.subtitles": "כתוביות",
    "media.copyLink": "העתק קישור",
    "media.getVlc": "הורדת VLC / הגדרה",
    "media.alwaysOpen": "תמיד לפתוח כך בפעם הבאה",
    "affirm.movieTitleAlt": "אישור בעלות",
    "affirm.movieBodyAlt": "אשרו שיש ברשותכם עותק חוקי של הסרט המקורי לפני ניגון העריכה.",
    "affirm.movieLabelAlt": "יש ברשותי עותק חוקי של הסרט המקורי",
    "affirm.movieTvConfirm": "יש לי, המשך",
    "affirm.movieTvNote": "נשמר לכל הסרטים במכשיר זה. ניתן לשנות בהגדרות.",
    "affirm.photoTitleAlt": "אישור לצפייה",
    "affirm.photoLabelAlt": "ברצוני לצפות בתמונות אלה",
    "affirm.photoTvConfirm": "הצג תמונות",
    "affirm.photoTvNote": "נשמר לכל התמונות במכשיר זה. ניתן לשנות בהגדרות.",
    "affirm.defaultBodyAlt": "אשרו כדי להמשיך.",
    "affirm.defaultTvConfirm": "אשר והמשך",
    "affirm.defaultTvNote": "נשמר להכל במכשיר זה. ניתן לשנות בהגדרות.",
    "media.previous": "הקודם",
    "media.next": "הבא",
    "media.volume": "עוצמה",
    "media.playStream": "נגן שידור",
    "media.resolving": "פותר…",
    "media.failed": "נכשל",
    "media.playing": "מנגן",
    "affirm.movieTitle": "לפני הניגון",
    "affirm.movieBody": "אשרו שיש לכם זכות לצפות בזה, או שהתוכן משותף בחופשיות.",
    "affirm.movieLabel": "אני מאשר/ת שמותר לי לצפות בזה",
    "affirm.photoTitle": "לפני הצפייה",
    "affirm.photoBody": "התמונות נשארות מוסתרות עד שתאשרו שברצונכם לצפות בהן.",
    "affirm.photoLabel": "אני מאשר/ת שברצוני לצפות בהן",
    "affirm.defaultTitle": "נא לאשר",
    "affirm.defaultBody": "נא לאשר לפני המשך.",
    "affirm.defaultLabel": "אני מאשר/ת",
    "affirm.ok": "אישור",
    "affirm.continue": "המשך",
    "affirm.tvConfirm": "המשך",
    "channels.network": "רשת",
    "channels.site": "האתר הזה",
    "channels.custom": "הערוצים שלך",
    "channels.add": "הוספת ערוץ",
    "channels.addName": "ערוץ",
    "channels.addServerToggle": "שרת אחר",
    "channels.addServer": "כתובת השרת",
    "channels.addServerHint": "השאירו ריק כדי להשתמש ב-Clevertree ‏(api.clevertree.chat).",
    "channels.addCancel": "ביטול",
    "channels.addSubmit": "הוספה",
    "channels.addInvalidName": "אותיות לטיניות, ספרות, ‎-‎ או ‎_‎ (עד 49 תווים), למשל ‎#my-channel‎.",
    "channels.addInvalidServer": "הזינו כתובת שרת כמו ‎https://chat.example.org‎.",
    "channels.remove": "הסרת ערוץ",
    "tracked.label": "בעיות",
    "tracked.aria": "בעיות במעקב",
    "channels.none": "אין ערוצים תואמים",
    "menu.server": "שרת צ'אט",
    "menu.serverHint": "מארח Clevertree לחדר זה. חיפוש ערוצים ואנשים על השרת המחובר.",
    "menu.serverUrl": "כתובת שרת",
    "menu.serverSave": "התחבר",
    "menu.serverInvalid": "הזן כתובת כמו https://api.clevertree.chat",
    "menu.serverSaved": "השרת עודכן",
    "menu.notifications": "התראות",
    "menu.notificationsHint": "התראות מקומיות בזמן שהאפליקציה מחוברת (לא דחיפה תמידית). בחרו ערוצים או הודעות ישירות.",
    "menu.notificationsEnable": "הפעלת התראות",
    "menu.notificationsChannels": "התראה עבור",
    "menu.notificationsSelectAll": "בחר הכול",
    "menu.notificationsClearAll": "נקה הכול",
    "menu.notificationsEmpty": "אין ערוצים עדיין. הוסיפו ערוצים או הודעות ישירות.",
    "menu.notificationsOsDenied": "הרשאת התראות נדחתה בהגדרות המערכת.",
    "channels.addOnServerHint": "מוסיף ערוץ בשרת שנבחר.",
    "channels.addServerSelect": "שרת",
    "channels.addServerNew": "הוסף שרת חדש…",
    "channels.addServerLabel": "תווית (אופציונלי)",
    "channels.addServerUrl": "כתובת שרת",
    "channels.home": "Clevertree (בית)",
    "channels.externalBadge": "חיצוני",
    "channels.direct": "הודעות ישירות",
    "si.noRepo": "אין מאגר לערוץ זה",
    "si.noRepoHint": "לשרת או לערוץ הזה אין מאגר tip משויך. לוח ה־SI נשאר ריק עד שיקושר אחד.",
    "chat.searchTitle": "חיפוש ערוצים ואנשים",
    "chat.searchHint": "בחרו שרת, ואז חפשו ערוצים או אנשים (וקובצים ב־Soulseek).",
    "chat.searchServer": "שרת",
    "chat.searchChannelsTab": "ערוצים",
    "chat.searchPeopleTab": "אנשים",
    "chat.searchFilesTab": "קבצים",
    "chat.searchPeoplePlaceholder": "כינוי לחיפוש…",
    "chat.searchFilesPlaceholder": "קובץ או אמן…",
    "chat.searchLoading": "מחפש…",
    "chat.searchEmpty": "אין תוצאות בשרת זה.",
    "chat.searchEmptyDirectHint": "אין אף אחד גלוי עם הכינוי הזה — עדיין אפשר לפתוח הודעה ישירה.",
    "chat.searchOpenDirect": "פתח הודעה ישירה",
    "chat.searchAuthTitle": "התחברות לשרת",
    "chat.searchAuthUser": "שם משתמש",
    "chat.searchAuthPass": "סיסמה",
    "chat.searchAuthSubmit": "התחבר",
    "chat.searchAuthHint": "נדרשת הזדהות לפני הצגת חדרים ברשת זו.",
    "chat.searchAuthFailed": "ההתחברות נכשלה. בדקו שם משתמש וסיסמה.",
    "chat.searchAuthNeeded": "התחברו כדי לחפש בשרת זה."
  }
};
/* </embedded-packs> */

  if (!builtins && typeof EMBEDDED_PACKS !== "undefined") builtins = EMBEDDED_PACKS;
  var packs = Object.create(null);
  var registry = [];
  var activeLang = "en";
  var activeDir = "ltr";
  var readyPromise = null;

  function isObj(v) {
    return v && typeof v === "object" && !Array.isArray(v);
  }

  var LANG_PREF_KEY = "clevertree.room.lang";
  var LANG_ALIASES = { iw: "he" };

  function normalizeCode(code) {
    var c = String(code || "")
      .trim()
      .toLowerCase()
      .replace(/_/g, "-");
    if (!c) return "";
    var base = c.split("-")[0];
    base = base || c;
    if (LANG_ALIASES[base]) return LANG_ALIASES[base];
    return base;
  }

  function readStoredLang() {
    try {
      var ls =
        root.localStorage ||
        (typeof localStorage !== "undefined" ? localStorage : null);
      if (!ls) return "";
      var raw = String(ls.getItem(LANG_PREF_KEY) || "")
        .trim()
        .toLowerCase();
      if (!raw || raw === "default") return "";
      return normalizeCode(raw);
    } catch (e) {
      return "";
    }
  }

  /**
   * UI preference: "default" (follow OS / page attribute) or a pack code.
   */
  function readStoredLangPref() {
    try {
      var ls =
        root.localStorage ||
        (typeof localStorage !== "undefined" ? localStorage : null);
      if (!ls) return "default";
      var raw = String(ls.getItem(LANG_PREF_KEY) || "")
        .trim()
        .toLowerCase();
      if (!raw || raw === "default") return "default";
      var c = normalizeCode(raw);
      return c && packKnown(c) ? c : "default";
    } catch (e) {
      return "default";
    }
  }

  function writeStoredLang(code) {
    var raw = String(code || "")
      .trim()
      .toLowerCase();
    try {
      var ls =
        root.localStorage ||
        (typeof localStorage !== "undefined" ? localStorage : null);
      if (!ls) return;
      if (!raw || raw === "default") {
        ls.removeItem(LANG_PREF_KEY);
        return;
      }
      var c = normalizeCode(raw);
      if (!c) {
        ls.removeItem(LANG_PREF_KEY);
        return;
      }
      ls.setItem(LANG_PREF_KEY, c);
    } catch (e) {}
  }

  function packDir(pack, code) {
    if (pack && isObj(pack.meta) && (pack.meta.dir === "rtl" || pack.meta.dir === "ltr")) {
      return pack.meta.dir;
    }
    for (var i = 0; i < registry.length; i++) {
      if (registry[i].code === code && (registry[i].dir === "rtl" || registry[i].dir === "ltr")) {
        return registry[i].dir;
      }
    }
    return code === "he" || code === "ar" || code === "fa" || code === "ur" ? "rtl" : "ltr";
  }

  function flattenPack(raw) {
    var out = Object.create(null);
    if (!isObj(raw)) return out;
    Object.keys(raw).forEach(function (k) {
      if (k === "meta") {
        out.meta = raw.meta;
        return;
      }
      var v = raw[k];
      if (typeof v === "string") out[k] = v;
    });
    if (isObj(raw.meta)) out.meta = raw.meta;
    return out;
  }

  function registerPack(raw) {
    var pack = flattenPack(raw);
    var code =
      (pack.meta && pack.meta.lang && normalizeCode(pack.meta.lang)) ||
      normalizeCode(raw && raw.lang) ||
      "";
    if (!code) return null;
    packs[code] = pack;
    var found = false;
    for (var i = 0; i < registry.length; i++) {
      if (registry[i].code === code) {
        registry[i].dir = packDir(pack, code);
        registry[i].name =
          (pack.meta && pack.meta.name) || registry[i].name || code;
        found = true;
        break;
      }
    }
    if (!found) {
      registry.push({
        code: code,
        dir: packDir(pack, code),
        name: (pack.meta && pack.meta.name) || code,
      });
    }
    return code;
  }

  function registerIndex(list) {
    if (!Array.isArray(list)) return;
    list.forEach(function (row) {
      if (!row || !row.code) return;
      var code = normalizeCode(row.code);
      if (!code) return;
      var existing = null;
      for (var i = 0; i < registry.length; i++) {
        if (registry[i].code === code) {
          existing = registry[i];
          break;
        }
      }
      if (existing) {
        if (row.dir === "rtl" || row.dir === "ltr") existing.dir = row.dir;
        if (row.name) existing.name = row.name;
      } else {
        registry.push({
          code: code,
          dir: row.dir === "rtl" ? "rtl" : "ltr",
          name: row.name || code,
        });
      }
    });
  }

  function scriptBaseUrl() {
    try {
      var scripts = document.getElementsByTagName("script");
      for (var i = scripts.length - 1; i >= 0; i--) {
        var src = scripts[i].src || "";
        if (src.indexOf("i18n.js") >= 0) {
          return new URL(".", src).toString();
        }
        if (src.indexOf("clevertree-room.js") >= 0) {
          return new URL(".", src).toString();
        }
      }
    } catch (e) {}
    try {
      return new URL("/fronts/room/", location.origin).toString();
    } catch (e2) {
      return "./";
    }
  }

  function fetchJson(url) {
    return fetch(url, { cache: "no-store" }).then(function (res) {
      if (!res.ok) throw new Error("i18n fetch " + res.status + " " + url);
      return res.json();
    });
  }

  function interpolate(str, vars) {
    if (!vars) return str;
    return String(str).replace(/\{(\w+)\}/g, function (_, k) {
      return vars[k] != null ? String(vars[k]) : "{" + k + "}";
    });
  }

  function t(key, vars) {
    var k = String(key || "");
    var pack = packs[activeLang];
    var en = packs.en;
    var val =
      (pack && typeof pack[k] === "string" && pack[k]) ||
      (en && typeof en[k] === "string" && en[k]) ||
      k;
    return interpolate(val, vars);
  }

  function packKnown(code) {
    var c = normalizeCode(code);
    if (!c) return false;
    if (packs[c]) return true;
    for (var i = 0; i < registry.length; i++) {
      if (registry[i].code === c) return true;
    }
    return false;
  }

  /** Browser / WebView locale list (navigator.languages). */
  function detectBrowserLang() {
    try {
      var nav =
        root.navigator ||
        (typeof navigator !== "undefined" ? navigator : null);
      var list =
        (nav && (nav.languages || (nav.language ? [nav.language] : []))) || [];
      for (var i = 0; i < list.length; i++) {
        var code = normalizeCode(list[i]);
        if (code && packKnown(code)) return code;
      }
    } catch (e) {}
    return "";
  }

  var PAGE_DEFAULT_META = "clevertree:default-lang";

  /** Page-level default from <meta name="clevertree:default-lang" content="he">. */
  function readPageDefaultLang() {
    try {
      var doc = root.document || (typeof document !== "undefined" ? document : null);
      if (!doc || !doc.querySelector) return "";
      var meta = doc.querySelector('meta[name="' + PAGE_DEFAULT_META + '"]');
      return normalizeCode(meta ? meta.getAttribute("content") : "");
    } catch (e) {
      return "";
    }
  }

  /**
   * Resolve active language:
   * explicit mount/query (not "default") → stored pack preference → page
   * default (mount defaultLang or meta clevertree:default-lang) →
   * browser/device locale → en.
   * Stored "default" / cleared pref means follow page attribute then OS.
   */
  function resolveLang(explicit, defaultLang) {
    var raw = String(explicit || "")
      .trim()
      .toLowerCase();
    var forced = raw === "default" ? "" : normalizeCode(explicit);
    if (forced) return forced;
    var stored = readStoredLang();
    if (stored && packKnown(stored)) return stored;
    var pageDefault = normalizeCode(defaultLang) || readPageDefaultLang();
    if (pageDefault && packKnown(pageDefault)) return pageDefault;
    var browser = detectBrowserLang();
    if (browser) return browser;
    return "en";
  }

  function detectLang(explicit, defaultLang) {
    return resolveLang(explicit, defaultLang);
  }

  function activate(lang, dirOverride, defaultLang) {
    var code = resolveLang(lang, defaultLang);
    if (!packs[code] && code !== "en") {
      /* Unknown / not loaded yet — English until ensure() loads the pack. */
      if (!packs[code]) code = packs.en ? "en" : code;
    }
    if (!packs[code] && packs.en) code = "en";
    activeLang = code;
    if (dirOverride === "rtl" || dirOverride === "ltr") activeDir = dirOverride;
    else activeDir = packDir(packs[code], code);
    return { lang: activeLang, dir: activeDir };
  }

  function applyTo(el) {
    if (!el || !el.setAttribute) return;
    try {
      el.setAttribute("lang", activeLang);
      el.setAttribute("dir", activeDir);
      el.setAttribute("data-lang", activeLang);
      el.setAttribute("data-dir", activeDir);
    } catch (e) {}
  }

  function applyDocument(doc) {
    doc = doc || (typeof document !== "undefined" ? document : null);
    if (!doc || !doc.documentElement) return;
    try {
      doc.documentElement.setAttribute("lang", activeLang);
      doc.documentElement.setAttribute("dir", activeDir);
    } catch (e) {}
  }

  function available() {
    return registry.slice();
  }

  function ensure(opts) {
    opts = opts || {};
    if (readyPromise) {
      return readyPromise.then(function () {
        activate(opts.lang, opts.dir, opts.defaultLang);
        if (opts.applyDocument !== false) applyDocument();
        return api;
      });
    }

    readyPromise = Promise.resolve()
      .then(function () {
        if (builtins) {
          if (builtins.index) registerIndex(builtins.index);
          if (builtins.en) registerPack(builtins.en);
          if (builtins.he) registerPack(builtins.he);
          Object.keys(builtins).forEach(function (k) {
            if (k === "index" || k === "en" || k === "he") return;
            if (isObj(builtins[k])) registerPack(builtins[k]);
          });
          return;
        }
        var base = opts.baseUrl || scriptBaseUrl();
        var indexUrl = new URL("i18n/index.json", base).toString();
        return fetchJson(indexUrl)
          .then(function (idx) {
            registerIndex(idx);
            var codes = {};
            (idx || []).forEach(function (row) {
              if (row && row.code) codes[normalizeCode(row.code)] = true;
            });
            codes.en = true;
            var want = resolveLang(opts.lang, opts.defaultLang);
            if (want) codes[want] = true;
            return Promise.all(
              Object.keys(codes).map(function (code) {
                if (packs[code]) return null;
                var url = new URL("i18n/" + code + ".json", base).toString();
                return fetchJson(url)
                  .then(registerPack)
                  .catch(function () {
                    return null;
                  });
              })
            );
          })
          .catch(function () {
            /* Offline / missing index: try en + resolved locale alone. */
            var base2 = opts.baseUrl || scriptBaseUrl();
            var jobs = ["en"];
            var want = resolveLang(opts.lang, opts.defaultLang);
            if (want && want !== "en") jobs.push(want);
            return Promise.all(
              jobs.map(function (code) {
                if (packs[code]) return null;
                return fetchJson(new URL("i18n/" + code + ".json", base2).toString())
                  .then(registerPack)
                  .catch(function () {
                    return null;
                  });
              })
            );
          });
      })
      .then(function () {
        activate(opts.lang, opts.dir, opts.defaultLang);
        if (opts.applyDocument !== false) applyDocument();
        return api;
      });

    return readyPromise;
  }

  /* Node / browser-with-embedded: packs already available. */
  if (builtins) {
    if (builtins.index) registerIndex(builtins.index);
    if (builtins.en) registerPack(builtins.en);
    if (builtins.he) registerPack(builtins.he);
    Object.keys(builtins).forEach(function (k) {
      if (k === "index" || k === "en" || k === "he") return;
      if (isObj(builtins[k])) registerPack(builtins[k]);
    });
    /* Auto-detect when possible; Node without navigator stays English. */
    activate("");
  }

  var api = {
    t: t,
    ensure: ensure,
    activate: activate,
    detectLang: detectLang,
    resolveLang: resolveLang,
    writeStoredLang: writeStoredLang,
    readStoredLang: readStoredLang,
    readStoredLangPref: readStoredLangPref,
    applyTo: applyTo,
    applyDocument: applyDocument,
    registerPack: registerPack,
    registerIndex: registerIndex,
    available: available,
    get lang() {
      return activeLang;
    },
    get dir() {
      return activeDir;
    },
    normalizeCode: normalizeCode,
    readPageDefaultLang: readPageDefaultLang,
    LANG_PREF_KEY: LANG_PREF_KEY,
    PAGE_DEFAULT_META: PAGE_DEFAULT_META,
  };

  return api;
});
