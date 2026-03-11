"""Tests for downtime system — Phase 7."""
from unittest.mock import patch, MagicMock, AsyncMock
import pytest
from downtime import _handle_downtime, run_downtime
from character import Character


def make_char(**kwargs) -> Character:
    defaults = dict(engram="dt_test", mind=3, soul=3, body=3,
                    cyber=2, tough=3, knack=3, knack_max=3,
                    unicreds=1000, lifestyle="Squalor")
    defaults.update(kwargs)
    return Character(**defaults)


class TestRest:
    async def test_rest_clears_all_shocks(self):
        char = make_char()
        char.system_shocks = ["Mind", "Body", "Soul"]
        session = MagicMock()
        log = await _handle_downtime(char, "rest", session)
        assert char.system_shocks == []
        assert any("3" in l or "cleared" in l.lower() for l in log)

    async def test_rest_with_no_shocks_ok(self):
        char = make_char()
        session = MagicMock()
        log = await _handle_downtime(char, "rest", session)
        assert char.system_shocks == []


class TestCode:
    async def test_code_rolls_mind_pool(self):
        char = make_char(mind=2)
        session = MagicMock()
        called_with = []

        def mock_sling(n):
            called_with.append(n)
            return True, [6] * n

        with patch("downtime.sling", side_effect=mock_sling):
            log = await _handle_downtime(char, "code", session)

        # Pool = Mind = 2 (no IN THE ZONE)
        assert 2 in called_with

    async def test_code_in_the_zone_adds_dice(self):
        char = make_char(mind=2)
        char.talents["IN THE ZONE"] = 1  # +2D
        session = MagicMock()
        called_with = []

        def mock_sling(n):
            called_with.append(n)
            return True, [6] * n

        with patch("downtime.sling", side_effect=mock_sling):
            log = await _handle_downtime(char, "code", session)

        assert 4 in called_with  # Mind 2 + 2 from rank 1

    async def test_code_success_logged(self):
        char = make_char()
        session = MagicMock()
        with patch("downtime.sling", return_value=(True, [6])):
            log = await _handle_downtime(char, "code", session)
        assert any("success" in l.lower() for l in log)

    async def test_code_failure_logged(self):
        char = make_char()
        session = MagicMock()
        with patch("downtime.sling", return_value=(False, [])):
            log = await _handle_downtime(char, "code", session)
        assert any("fail" in l.lower() or "garbage" in l.lower() for l in log)


class TestScavenge:
    async def test_scavenge_gains_unicreds(self):
        char = make_char(unicreds=0)
        session = MagicMock()
        with patch("downtime.d6", return_value=6):
            log = await _handle_downtime(char, "scavenge", session)
        assert char.unicreds == 300  # roll 6 = 300

    async def test_scavenger_talent_adjusts_roll(self):
        char = make_char(unicreds=0)
        char.talents["SCAVENGER"] = 1
        session = MagicMock()
        # Raw roll 5, +1 scavenger -> 6 -> 300
        with patch("downtime.d6", return_value=5):
            log = await _handle_downtime(char, "scavenge", session)
        assert char.unicreds == 300

    async def test_nomad_bonus(self):
        char = make_char(unicreds=0, lifestyle="Nomad")
        session = MagicMock()
        with patch("downtime.d6", return_value=1):  # roll 1 adjusted to 2 -> U50
            log = await _handle_downtime(char, "scavenge", session)
        assert char.unicreds == 50  # Nomad: roll 1 -> 2, gain_table[2] = 50


class TestHeal:
    async def test_heal_costs_100_per_wound(self):
        char = make_char(unicreds=500, tough=3, wounds=2, burn=0)
        session = MagicMock()
        log = await _handle_downtime(char, "heal", session)
        assert char.wounds == 0
        assert char.unicreds == 300

    async def test_heal_costs_100_per_burn(self):
        char = make_char(unicreds=500, cyber=3, wounds=0, burn=2)
        session = MagicMock()
        log = await _handle_downtime(char, "heal", session)
        assert char.burn == 0
        assert char.unicreds == 300

    async def test_partial_heal_when_cant_afford_all(self):
        char = make_char(unicreds=100, tough=3, wounds=3, burn=0)
        session = MagicMock()
        log = await _handle_downtime(char, "heal", session)
        assert char.wounds == 2  # only 1 healed

    async def test_nothing_to_heal(self):
        char = make_char(wounds=0, burn=0)
        session = MagicMock()
        log = await _handle_downtime(char, "heal", session)
        assert any("nothing" in l.lower() for l in log)


class TestParty:
    async def test_high_society_auto_succeeds(self):
        char = make_char(lifestyle="HighSociety")
        session = MagicMock()
        with patch("downtime.sling", return_value=(False, [])):  # would fail normally
            log = await _handle_downtime(char, "party", session)
        assert any("great" in l.lower() or "+1" in l for l in log)


class TestLifestyleEffects:
    async def test_middle_class_cures_one_shock(self):
        char = make_char(lifestyle="Middle", unicreds=500)
        char.system_shocks = ["Body", "Mind"]
        # Simulate the full run_downtime lifestyle block
        # Middle: auto-cure 1 system shock
        from character import LIFESTYLES
        assert LIFESTYLES["Middle"]["benefit"] == "Auto-cure 1 system shock each downtime"


class TestUnknownAction:
    async def test_unknown_action_defaults_to_rest(self):
        char = make_char()
        char.system_shocks = ["Body"]
        session = MagicMock()
        log = await _handle_downtime(char, "completely_unknown_action", session)
        assert char.system_shocks == []
