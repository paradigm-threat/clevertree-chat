"""#staff / #inbox moderated speak (+ntm) + admin/bridge voice."""

from __future__ import annotations

import unittest
from unittest import mock

from clevertree_chat.irc_bridge import IrcBridge


class _FakeModeClient:
    def __init__(self) -> None:
        self.nick = "clevertree-si"
        self.ready = True
        self.modes: list[tuple[str, str]] = []

    def mode(self, channel: str, spec: str) -> None:
        self.modes.append((channel, spec))


class _StaffCfg:
    administrators = ("clevertree",)


class ModeratedChannelModeTests(unittest.TestCase):
    def test_ensure_inbox_modes_applies_ntm_and_voices(self) -> None:
        bridge = IrcBridge.__new__(IrcBridge)
        client = _FakeModeClient()
        bridge._client = client  # type: ignore[attr-defined]
        with mock.patch(
            "clevertree_chat.staff_roles.load_staff_config", return_value=_StaffCfg()
        ):
            bridge._ensure_inbox_modes()
        self.assertIn(("#inbox", "+ntm"), client.modes)
        self.assertIn(("#inbox", "+v clevertree"), client.modes)
        self.assertIn(("#inbox", "+o clevertree-si"), client.modes)
        self.assertIn(("#inbox", "+v clevertree-si"), client.modes)

    def test_ensure_staff_modes_still_targets_staff(self) -> None:
        bridge = IrcBridge.__new__(IrcBridge)
        client = _FakeModeClient()
        bridge._client = client  # type: ignore[attr-defined]
        with mock.patch(
            "clevertree_chat.staff_roles.load_staff_config", return_value=_StaffCfg()
        ):
            bridge._ensure_staff_modes()
        self.assertIn(("#staff", "+ntm"), client.modes)
        self.assertIn(("#staff", "+v clevertree"), client.modes)


if __name__ == "__main__":
    unittest.main()
