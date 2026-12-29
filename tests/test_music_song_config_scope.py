import unittest
from unittest.mock import patch

from clevertree_chat import mcp_auth, service_registry as registry


class SongConfigurationScopeTest(unittest.TestCase):
    def test_scopes_updates_to_the_music_catalog_and_owner(self):
        service = registry.MUSIC_SONG_CONFIG_SERVICE
        profile = {
            "authority": "relay-gateway",
            "authentication": "passkey-approval",
            "issuer": "https://api.clevertree.chat/mcp",
            "endpoint": "https://pub1.relaygateway.net/api/mcp/clevos-music",
            "subject": f"service:{service}",
            "label": "Clevertree Music song configuration",
            "audience": "clevos-music",
            "branch": "main",
            "scope": "music.song-config.write",
            "tools": ["music_song_config_get", "music_song_config_update"],
            "allowed_accounts": ["clevertree"],
        }
        with patch.object(registry, "_catalog", return_value={service: profile}):
            principal = {
                "role": registry.GATEWAY_ROLE,
                "service_id": service,
                "gateway_account": "clevertree",
                "gateway_policy": mcp_auth._gateway_revision(registry.profile(service)),
            }
            with patch.object(mcp_auth, "resolve_session_token", return_value=principal):
                grant = mcp_auth.gateway_grant("fixture", "clevos-music")
                self.assertEqual(grant["tools"], profile["tools"])
                self.assertEqual(grant["scope"], profile["scope"])
                self.assertFalse(mcp_auth.gateway_grant("fixture", "clevos-music-taste")["active"])
            self.assertFalse(registry.account_allowed(service, "other"))
