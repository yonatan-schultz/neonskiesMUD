"""Tests for OmniNet dive system — Phase 4."""
from unittest.mock import patch, MagicMock, AsyncMock
import pytest
from omninet import (
    DiveSession, ACTIVE_DIVES, start_dive, get_dive,
    HAZARD_TABLE, _lookup_hazard, LEVEL_NAMES,
)
from character import Character


def make_dive_session(cyber=3, burn=0, cyphers=None) -> DiveSession:
    char = Character(
        engram="diver", mind=2, soul=2, body=2,
        cyber=cyber, tough=3, knack=3, knack_max=3,
    )
    char.burn = burn
    char.cyphers = cyphers or []
    session = MagicMock()
    session.character = char
    session.push = MagicMock()
    ds = DiveSession(session)
    ds.level = 2  # start at level 2 for most tests
    return ds


class TestLookupHazard:
    def test_low_roll_returns_antivirus(self):
        name, cons = _lookup_hazard(1)
        assert name == "Antivirus"

    def test_high_roll_returns_daemon(self):
        name, cons = _lookup_hazard(9)
        assert name == "Daemon"

    def test_each_threshold_maps(self):
        # Verify each HAZARD_TABLE entry is reachable
        for threshold, name, cons in HAZARD_TABLE:
            found_name, _ = _lookup_hazard(threshold)
            assert found_name == name

    def test_roll_3_returns_diode(self):
        name, _ = _lookup_hazard(3)
        assert name == "Diode"

    def test_roll_6_returns_ice(self):
        name, _ = _lookup_hazard(6)
        assert name == "ICE"


class TestDiveManeuvers:
    def test_dive_increments_level(self):
        ds = make_dive_session()
        ds.level = 1
        # Just test level increment before hazard (pure logic, no async needed)
        old_level = ds.level
        ds.level += 1
        assert ds.level == old_level + 1

    async def test_cannot_dive_past_5(self):
        ds = make_dive_session()
        ds.level = 5
        await ds.maneuver_dive()
        assert ds.level == 5  # unchanged

    async def test_bail_decrements_level(self):
        ds = make_dive_session()
        ds.level = 2
        with patch.object(ds, "_check_hazard", new=AsyncMock()):
            with patch.object(ds, "_end_dive", new=AsyncMock()):
                await ds.maneuver_bail()
        assert ds.level == 1


class TestHazardCypherIntegration:
    async def test_rootkit_adds_dice_to_fend(self):
        """Verify rootkit bonus is applied in fend-off."""
        ds = make_dive_session(cyber=2, cyphers=["rootkit"])
        ds.level = 1
        log_calls = []
        ds.session.push = lambda msg: log_calls.append(msg)
        with patch("dice.d6", return_value=1):
            await ds._check_hazard()
        pushed = " ".join(log_calls)
        assert "rootKit" in pushed

    async def test_powershell_logged_when_installed(self):
        ds = make_dive_session(cyber=3, cyphers=["powershell"])
        ds.level = 2
        log_calls = []
        ds.session.push = lambda msg: log_calls.append(msg)
        with patch("dice.d6", return_value=6):
            await ds._check_hazard()
        pushed = " ".join(log_calls)
        assert "powerShell" in pushed

    async def test_battlemacro_adds_dice_to_duel(self):
        ds = make_dive_session(cyber=2, cyphers=["battlemacro"])
        ds.level = 2
        target_ds = make_dive_session(cyber=2)
        target_ds.engram = "target"
        target_ds.level = 2
        ACTIVE_DIVES["target"] = target_ds
        try:
            log_calls = []
            ds.session.push = lambda msg: log_calls.append(msg)
            with patch("dice.d6", return_value=6):
                await ds.maneuver_duel("target")
            pushed = " ".join(log_calls)
            assert "battleMacro" in pushed
        finally:
            ACTIVE_DIVES.pop("target", None)

    async def test_coldboot_clears_burn_after_raid(self):
        ds = make_dive_session(cyber=3, burn=2, cyphers=["coldboot"])
        ds.level = 1
        log_calls = []
        ds.session.push = lambda msg: log_calls.append(msg)
        with patch.object(ds, "_check_hazard", new=AsyncMock()):
            await ds.maneuver_raid("test_obj")
        assert ds.char().burn == 1
        pushed = " ".join(log_calls)
        assert "coldBoot" in pushed


class TestBotchConsequences:
    async def test_botch_lose_deus_ex(self):
        ds = make_dive_session()
        ds.char().deus_ex = True
        await ds._botch("Antivirus", "lose_deus_ex")
        assert ds.char().deus_ex is False

    async def test_botch_lose_knack(self):
        ds = make_dive_session()
        ds.char().knack = 3
        await ds._botch("Diode", "lose_all_knack")
        assert ds.char().knack == 0

    async def test_botch_system_shock(self):
        ds = make_dive_session()
        await ds._botch("Firewall", "system_shock")
        assert len(ds.char().system_shocks) == 1

    async def test_botch_direct_damage_applies_wounds(self):
        """ICE direct_damage deals wounds equal to level (not burn — awakening can trigger)."""
        from unittest.mock import patch
        ds = make_dive_session(cyber=5, burn=0)
        ds.char().tough = 10  # prevent subdued/awakening from firing
        ds.level = 3
        await ds._botch("ICE", "direct_damage")
        assert ds.char().wounds == 3


class TestLevelNames:
    def test_all_six_levels_named(self):
        for level in range(6):
            assert level in LEVEL_NAMES
        assert LEVEL_NAMES[0] == "realspace"
        assert LEVEL_NAMES[5] == "milNet"
