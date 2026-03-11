"""Tests for Sync resolution — Phase 5."""
from unittest.mock import patch, MagicMock
import pytest
from syncs import do_sync, _do_spike, _do_reboot, _do_interface, interface_sync_freeform
from combat import Combatant
from character import Character
from npc import NPC


def make_player_combatant(engram="hacker", cyber=3, burn=0, cyphers=None) -> Combatant:
    char = Character(engram=engram, mind=2, soul=2, body=2,
                     cyber=cyber, tough=3, knack=3, knack_max=3)
    char.burn = burn
    char.cyphers = cyphers or []
    session = MagicMock()
    session.character = char
    return Combatant(engram=engram, is_player=True, session=session)


def make_npc_combatant(engram="target", cyber=2) -> Combatant:
    npc = NPC(
        id=engram, name="Target", role="hostile",
        home_room="test_room", description="A target.",
        body=2, mind=2, soul=2, cyber=cyber, tough=3, knack=2,
    )
    return Combatant(engram=engram, is_player=False, npc=npc)


class TestSpike:
    def test_spike_success_inflicts_wound(self):
        attacker = make_player_combatant(cyber=3)
        defender = make_npc_combatant(cyber=1)
        with patch("dice.d6", return_value=6):
            log = _do_spike(attacker, defender, hacker_cyber=3, ace_rank=0)
        assert any("hit" in l.lower() or "damage" in l.lower() for l in log)

    def test_spike_failure_applies_burn_to_attacker(self):
        attacker = make_player_combatant(cyber=3, burn=0)
        defender = make_npc_combatant(cyber=3)
        with patch("dice.d6", return_value=1):  # always fail
            log = _do_spike(attacker, defender, hacker_cyber=1, ace_rank=0)
        assert attacker.session.character.burn >= 1

    def test_mindlance_bonus_logged(self):
        attacker = make_player_combatant(cyber=3, cyphers=["mindlance"])
        defender = make_npc_combatant()
        with patch("dice.d6", return_value=6):
            log = _do_spike(attacker, defender, hacker_cyber=3, ace_rank=0, mindlance=True)
        assert any("mindLance" in l for l in log)

    async def test_null_cannot_sync(self):
        attacker = make_player_combatant()
        attacker.session.character.no_neuralnet = True
        defender = make_npc_combatant()
        log = await do_sync(attacker, defender, "spike")
        assert any("null" in l.lower() or "cannot" in l.lower() for l in log)


class TestReboot:
    def test_reboot_success_marks_hindered(self):
        attacker = make_player_combatant(cyber=3)
        defender = make_npc_combatant(cyber=1)
        with patch("dice.d6", return_value=6):
            log = _do_reboot(attacker, defender, hacker_cyber=3, ace_rank=0)
        assert defender.hindered is True

    def test_reboot_failure_burns_attacker(self):
        attacker = make_player_combatant(cyber=2, burn=0)
        defender = make_npc_combatant(cyber=5)
        with patch("dice.d6", return_value=1):
            log = _do_reboot(attacker, defender, hacker_cyber=1, ace_rank=0)
        assert attacker.session.character.burn >= 1

    def test_biosflash_bonus_on_reboot(self):
        attacker = make_player_combatant(cyber=3, cyphers=["biosflash"])
        defender = make_npc_combatant()
        with patch("dice.d6", return_value=6):
            log = _do_reboot(attacker, defender, hacker_cyber=3, ace_rank=0, biosflash=True)
        assert any("biosFlash" in l for l in log)


class TestInterface:
    def test_interface_success(self):
        attacker = make_player_combatant(cyber=4)
        defender = make_npc_combatant(cyber=1)
        with patch("dice.d6", return_value=6):
            log = _do_interface(attacker, defender, hacker_cyber=4, ace_rank=0)
        assert any("established" in l.lower() or "control" in l.lower() for l in log)

    def test_interface_failure_burns(self):
        attacker = make_player_combatant(cyber=1, burn=0)
        defender = make_npc_combatant(cyber=5)
        with patch("dice.d6", return_value=1):
            log = _do_interface(attacker, defender, hacker_cyber=1, ace_rank=0)
        assert attacker.session.character.burn >= 1

    def test_bitflip_bonus_logged(self):
        attacker = make_player_combatant(cyber=3, cyphers=["bitflip"])
        defender = make_npc_combatant()
        with patch("dice.d6", return_value=6):
            log = _do_interface(attacker, defender, hacker_cyber=3, ace_rank=0, bitflip=True)
        assert any("bitFlip" in l for l in log)


class TestFreeformSync:
    async def test_success_returns_true(self):
        char = Character(engram="h", mind=2, soul=2, body=2, cyber=4, tough=3,
                         knack=2, knack_max=2)
        with patch("dice.d6", return_value=6):
            ok, log = await interface_sync_freeform(char, "door", "appliance")
        assert ok is True

    async def test_failure_returns_false_and_burns(self):
        char = Character(engram="h2", mind=2, soul=2, body=2, cyber=1, tough=3,
                         knack=2, knack_max=2)
        with patch("dice.d6", return_value=1):
            ok, log = await interface_sync_freeform(char, "corp server", "corporate")
        assert ok is False
        assert char.burn >= 1

    async def test_bitflip_bonus_in_freeform(self):
        char = Character(engram="h3", mind=2, soul=2, body=2, cyber=2, tough=3,
                         knack=2, knack_max=2)
        char.cyphers = ["bitflip"]
        with patch("dice.d6", return_value=6):
            ok, log = await interface_sync_freeform(char, "terminal", "public")
        assert any("bitFlip" in l for l in log)

    async def test_null_cannot_freeform_sync(self):
        char = Character(engram="null", mind=2, soul=2, body=2, cyber=0, tough=3,
                         knack=2, knack_max=2, no_neuralnet=True)
        ok, log = await interface_sync_freeform(char, "machine", "residential")
        assert ok is False
        assert any("null" in l.lower() or "cannot" in l.lower() for l in log)

    def test_government_device_hardest(self):
        """Government environment (cyber 5) should be harder than appliance (cyber 1)."""
        from syncs import DEVICE_CYBER
        assert DEVICE_CYBER["government"] > DEVICE_CYBER["appliance"]
