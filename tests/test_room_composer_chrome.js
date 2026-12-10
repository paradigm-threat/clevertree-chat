/**
 * Static guards for composer chrome expand/collapse race fixes.
 * Companion to tests/e2e/room-composer-chrome.spec.ts.
 */
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const root = path.join(__dirname, "..");
const roomJs = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.js"),
  "utf8"
);

assert.ok(
  /function suppressHistoryCollapse\s*\(/.test(roomJs),
  "suppressHistoryCollapse helper required"
);
assert.ok(
  /suppressHistoryCollapse\(CHROME_MS\s*\+\s*280\)/.test(roomJs),
  "setChromeState / focusComposer must suppress history-scroll collapse across chrome anim"
);
assert.ok(
  /suppressHistoryScrollCollapse\s*\|\|\s*state\.chromeAnimTimer/.test(roomJs) ||
    /state\.suppressHistoryScrollCollapse\s*\|\|\s*state\.chromeAnimTimer/.test(
      roomJs
    ),
  "history scroll handler must ignore layout reflow during chrome anim"
);
assert.ok(
  /suppressHistoryCollapse\(160\)/.test(roomJs),
  "keepComposerInView must suppress before programmatic history scroll"
);
assert.ok(
  /pointerdown/.test(roomJs) &&
    /draft\.addEventListener\(\s*["']pointerdown["']/.test(roomJs),
  "draft pointerdown should expand before focus races on WebViews"
);
assert.ok(
  /document\.activeElement\s*!==\s*draft/.test(roomJs),
  "applyComposerClass should not re-focus when already focused"
);
assert.ok(
  /function holdComposer\s*\(/.test(roomJs) &&
    /holdComposerOpen/.test(roomJs),
  "holdComposer must block scroll-collapse while focusing the draft"
);
assert.ok(
  /function isLandscapeChrome\s*\(/.test(roomJs) &&
    /data-chrome/.test(roomJs) &&
    /gutter-si/.test(roomJs) &&
    /PANEL_W_KEY/.test(roomJs) &&
    /clevertree\.room\.panelWidths/.test(roomJs),
  "row chrome mode + resize gutters + persisted panel widths required"
);
assert.ok(
  /data-chrome", row \? "row" : "stack"/.test(roomJs) ||
    /"row" : "stack"/.test(roomJs),
  "landscape/desktop must use data-chrome=row with persisted % panels"
);
assert.ok(
  /draft\.focus\(\)/.test(roomJs) &&
    /holdComposer\(CHROME_MS/.test(roomJs),
  "focusComposer must focus draft in-gesture before chrome expand"
);
assert.ok(
  /function wireChromeSwipe\s*\(/.test(roomJs) &&
    /wireChromeSwipe\(aiPanel,\s*["']down["']\)/.test(roomJs) &&
    /wireChromeSwipe\(composerEl,\s*["']up["']\)/.test(roomJs) &&
    !/wireChromeSwipe\(history\)/.test(roomJs),
  "swipes bind to SI/composer shells only — not scrolling history"
);
assert.ok(
  /function collapseChrome\(\)\s*\{[\s\S]{0,280}user controls/.test(roomJs) &&
    !/function collapseChrome\(\)\s*\{[\s\S]{0,280}setSiExpanded\(false\)/.test(roomJs) &&
    !/function collapseChrome\(\)\s*\{[\s\S]{0,280}setComposerExpanded\(false\)/.test(roomJs),
  "log interaction does not close the composer or the SI panel"
);
assert.ok(
  /function normalizeMirrors\s*\(/.test(roomJs) &&
    /function roomAssetUrl\s*\(/.test(roomJs) &&
    /roomAssetUrl\(\s*["']channel-policy\.json["']\s*\)/.test(roomJs),
  "mirrors must normalize bare hosts; channel-policy loads from script URL"
);
assert.ok(
  /data-role="chat-log-title">'\s*\+\s*title/.test(roomJs) ||
    /chat-log-title">' \+[\s\S]{0,40}title/.test(roomJs),
  "chat-log head title must seed from opts.title on mount"
);
assert.ok(
  /data-role="chat-log-head"/.test(roomJs) &&
    /data-role="channel-switch"/.test(roomJs) &&
    /si-rail-head[\s\S]{0,400}si-tabs/.test(roomJs) &&
    !/data-role="si-title"/.test(roomJs),
  "SI head is menu+tabs; channel switch lives on chat-log-head"
);
assert.ok(
  /data-role="log-filter"/.test(roomJs) &&
    /data-role="log-filter-menu"/.test(roomJs) &&
    /data-role="log-search"/.test(roomJs) &&
    /data-role="log-filter-options"/.test(roomJs) &&
    !/data-role="log-attr"/.test(roomJs) &&
    /function setLogFilterMenuOpen\s*\(/.test(roomJs),
  "log search lives inside filter/topic dropdown (not a persistent input row)"
);

const roomCss = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.css"),
  "utf8"
);
assert.ok(
  /\.log-filter-menu/.test(roomCss) &&
    /\.log-filter-option/.test(roomCss) &&
    !/\.log-attr\s*\{/.test(roomCss),
  "filter dropdown styles replace the always-visible log-attr select"
);
assert.ok(
  /data-chrome="row"/.test(roomCss) &&
    /--ct-si-w:\s*60%/.test(roomCss) &&
    /chat-stack/.test(roomCss) &&
    /col-resize/.test(roomCss),
  "row CSS must default to resizable ~60% SI + chat-stack"
);
assert.ok(
  /data-chrome="row"\] \.si-panel\.si-collapsed \.si-strip-body/.test(roomCss) &&
    /si-animating/.test(roomCss) &&
    /chat-animating/.test(roomCss) &&
    /function setSiExpanded\s*\(/.test(roomJs) &&
    /animateColumnToggle/.test(roomJs) &&
    /onDone/.test(roomJs) &&
    /commitLayoutDom/.test(roomJs),
  "SI panel show/hide uses the same sliding column tween as chat"
);
assert.ok(
  /data-role="chat-stack"/.test(roomJs),
  "room shell must wrap chat log + composer in chat-stack"
);
assert.ok(
  /data-role="ext-open"/.test(roomJs) &&
    /rail\.chat/.test(roomJs) &&
    /setChatHidden/.test(roomJs) &&
    /onExtOpenBtnClick/.test(roomJs) &&
    /layoutMode === "si"\) setLayoutMode\("split"\)/.test(roomJs) &&
    /layoutMode !== "si"/.test(roomJs) &&
    !/probeExtPresence/.test(roomJs) &&
    !/ext-open-menu/.test(roomJs) &&
    !/probeExtHandoff/.test(roomJs) &&
    !/textContent = "Open Chat"/.test(roomJs) &&
    !/setExtPanelOpen/.test(roomJs) &&
    !/chrome\.runtime\.sendMessage/.test(roomJs),
  "Chat rail toggle leaves SI-only layout and does not detect the extension"
);
assert.ok(
  /function animateColumnToggle\(/.test(roomJs) &&
    /setAttribute\("data-mode", shown \? "hide" : "show"\)/.test(roomJs) &&
    /chat-animating/.test(roomJs) &&
    /si-animating/.test(roomJs) &&
    /data-chat/.test(roomJs) &&
    /data-si/.test(roomJs) &&
    /extOpenBtn\.onclick = function \(ev\)[\s\S]{0,160}stopPropagation/.test(
      roomJs
    ) &&
    /transitionend/.test(roomJs),
  "Chat and SI panel share the sliding column tween"
);
assert.ok(
  /data-role="chrome-fullscreen"/.test(roomJs) &&
    /function enterEdgeDock\s*\(/.test(roomJs) &&
    /function toggleChromeFullscreen\s*\(/.test(roomJs) &&
    /function exitToNormal\s*\(/.test(roomJs) &&
    !/<button type="button" class="dock-option"[^>]*data-dock-pos="fullscreen"/.test(
      roomJs
    ),
  "Fullscreen is a separate chrome control; dock menu is edges only"
);
assert.ok(
  /data-chat="hidden"/.test(roomCss) &&
    /data-si="hidden"/.test(roomCss) &&
    /\.chat-animating/.test(roomCss) &&
    /\.si-animating/.test(roomCss) &&
    /prefers-reduced-motion/.test(roomCss) &&
    /\.si-ext-open/.test(roomCss) &&
    !/data-ext="handoff"/.test(roomCss),
  "hide-chat / hide-SI CSS only; no auto-handoff full-bleed rules"
);

assert.ok(
  /data-role="nick-input"/.test(roomJs) &&
    /clevertree\.nick/.test(roomJs) &&
    /action:\s*["']name["']/.test(roomJs) &&
    /currentNick\s*\(/.test(roomJs) &&
    !/nick:\s*opts\.nick\s*\|\|\s*["']you["']/.test(roomJs),
  "composer nick field + localStorage; posts must not hard-code nick you"
);
assert.ok(
  /data-role="identity-section"/.test(roomJs) &&
    /passkey-register/.test(roomJs) &&
    /nick-passphrase-reclaim/.test(roomJs),
  "room menu Identity section: passkey + nick passphrase"
);
assert.ok(
  /PUBLIC_NOTICE_ACK_KEY\s*=\s*["']clevertree\.room\.publicPostAck\.v1["']/.test(
    roomJs
  ) &&
    /PRIVACY_BANNER_LEGACY_KEY\s*=\s*["']clevertree\.room\.privacyBannerHidden\.v1["']/.test(
      roomJs
    ) &&
    /function persistPublicNoticeAck\s*\(/.test(roomJs) &&
    /function clearPublicNoticeAck\s*\(/.test(roomJs) &&
    /composePrivacyDismiss\.onclick[\s\S]{0,120}persistPublicNoticeAck/.test(
      roomJs
    ) &&
    /data-role="confirm"[\s\S]{0,200}persistPublicNoticeAck/.test(roomJs) &&
    /data-role="public-notice-ack-switch"/.test(roomJs) &&
    /publicNoticeAcked\(\)/.test(roomJs),
  "composer privacy X and Post publicly share one permanent ack; Advanced can clear"
);
assert.ok(
  /NICK_SAVED_PASS_KEY\s*=\s*["']clevertree\.nick\.savedPass\.v1["']/.test(
    roomJs
  ) &&
    /function writeSavedNickPass\s*\(/.test(roomJs) &&
    /function clearSavedNickPass\s*\(/.test(roomJs) &&
    /data-role="reserved-nick-save"/.test(roomJs) &&
    /data-role="nick-passphrase-save"/.test(roomJs) &&
    /applyNickPassSave\(/.test(roomJs) &&
    /nick\.reservedSavePassword/.test(roomJs) &&
    /function ensureReservedUnlocked\s*\(/.test(roomJs) &&
    /function promptAndUnlockReservedNick\s*\(/.test(roomJs) &&
    /reservedUnlockInflight/.test(roomJs) &&
    /initialError/.test(roomJs),
  "saved pass auto-unlocks; modal only on wrong/missing pass with error UI"
);
assert.ok(
  /ENTER_REVERSE_KEY\s*=\s*["']clevertree\.room\.enterReverse\.v1["']/.test(
    roomJs
  ) &&
    /function submitComposer\s*\(/.test(roomJs) &&
    /data-role="enter-reverse-switch"/.test(roomJs) &&
    /draft\.addEventListener\(\s*["']keydown["']/.test(roomJs) &&
    /wantSend\s*=\s*reverse\s*\?\s*!!ev\.shiftKey\s*:\s*!ev\.shiftKey/.test(
      roomJs
    ) &&
    /menu\.enterReverse/.test(roomJs),
  "Enter sends by default; settings can reverse to Shift+Enter send"
);
assert.ok(
  /addEventListener\("input"/.test(roomJs) &&
    /addEventListener\("change"/.test(roomJs) &&
    /persistNickToServer\(nick\)/.test(roomJs) &&
    /aria-hidden/.test(roomJs),
  "nick input persists on change/blur; send also persists; lock badge aria-hidden"
);

assert.ok(
  /nick-row/.test(roomJs) &&
    /nick-conn-dot/.test(roomJs) &&
    /nick-conn-action/.test(roomJs) &&
    /function syncNickConnUi\s*\(/.test(roomJs) &&
    /nick\.actionFinishLogin/.test(roomJs) &&
    /nick\.actionRetry/.test(roomJs),
  "composer nick-row status dot + action + syncNickConnUi"
);
const nickRowCss = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.css"),
  "utf8"
);
assert.ok(
  /\.nick-row/.test(nickRowCss) &&
    /\.nick-conn-dot/.test(nickRowCss) &&
    /data-state="connected"/.test(nickRowCss),
  "composer nick-row CSS states"
);
assert.ok(
  /syncNickConnUi\(\)/.test(roomJs) && /setConnUi\s*\(/.test(roomJs),
  "setConnUi and refreshIdentityUi refresh nick-row status"
);

console.log("test_room_composer_chrome.js: ok");
