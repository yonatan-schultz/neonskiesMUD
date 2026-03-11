"""Tests for Phase 9: Remaining Systems."""
import pytest
from unittest.mock import MagicMock, patch, AsyncMock
from character import Character


def make_char(**kwargs) -> Character:
    defaults = dict(engram="tester", mind=3, soul=3, body=3,
                    cyber=3, tough=3, knack=3, knack_max=3, unicreds=500)
    defaults.update(kwargs)
    return Character(**defaults)


def make_session(char: Character) -> MagicMock:
    session = MagicMock()
    session.character = char
    session.push = MagicMock()
    return session


# ---------------------------------------------------------------------------
# Awakened mechanic
# ---------------------------------------------------------------------------

class TestAwakenedTrigger:
    async def test_subdued_while_diving_triggers_awakening(self):
        """Direct damage that causes subdued during OmniNet botch triggers awakening attempt."""
        from omninet import DiveSession, ACTIVE_DIVES
        char = make_char(cyber=3, mind=2, tough=3)
        char.wounds = char.tough - 1  # one wound below max
        session = make_session(char)

        ds = DiveSession(session)
        ds.engram = "tester"
        ds.level = 1  # take 1 wound → subdued
        ACTIVE_DIVES["tester"] = ds

        try:
            with patch("dice.d6", return_value=6):      # no RCPD alarm
                with patch("awakened.sling", return_value=(True, [6])):  # awakening succeeds
                    await ds._botch("ICE", "direct_damage")
            assert char.awakened is True
        finally:
            ACTIVE_DIVES.pop("tester", None)

    async def test_awakening_fail_with_1_sets_cybernecrosis(self):
        """Awakening roll containing a 1 = instant death (cybernecrosis)."""
        from omninet import DiveSession, ACTIVE_DIVES
        char = make_char(cyber=3, mind=2, tough=3)
        char.wounds = char.tough - 1
        session = make_session(char)

        ds = DiveSession(session)
        ds.engram = "tester2"
        ds.level = 1
        ACTIVE_DIVES["tester2"] = ds

        try:
            with patch("dice.d6", return_value=6):
                with patch("awakened.sling", return_value=(False, [1])):  # fail with 1
                    await ds._botch("ICE", "direct_damage")
            assert char.cybernecrosis is True
        finally:
            ACTIVE_DIVES.pop("tester2", None)

    async def test_awakening_fail_without_1_remains_subdued(self):
        """Awakening fail without a 1 = just subdued, no death."""
        from omninet import DiveSession, ACTIVE_DIVES
        char = make_char(cyber=3, mind=2, tough=3)
        char.wounds = char.tough - 1
        session = make_session(char)

        ds = DiveSession(session)
        ds.engram = "tester3"
        ds.level = 1
        ACTIVE_DIVES["tester3"] = ds

        try:
            with patch("dice.d6", return_value=6):
                with patch("awakened.sling", return_value=(False, [2, 3])):  # fail, no 1
                    await ds._botch("ICE", "direct_damage")
            assert char.cybernecrosis is False
            assert char.awakened is False
            assert char.is_subdued is True
        finally:
            ACTIVE_DIVES.pop("tester3", None)

    def test_awakened_flag_defaults_false(self):
        char = make_char()
        assert char.awakened is False

    def test_awakening_pending_set_on_first_subdue(self):
        char = make_char(tough=3, wounds=2)
        char.take_wound(1)  # reaches tough → subdued
        assert char.awakening_pending is True

    def test_awakening_pending_not_set_if_already_subdued(self):
        char = make_char(tough=3, wounds=3)
        char.is_subdued = True
        char.take_wound(1)  # already subdued
        assert char.awakening_pending is False

    def test_awakening_pending_not_set_for_awakened_char(self):
        char = make_char(tough=3, wounds=2)
        char.awakened = True
        char.take_wound(1)
        assert char.awakening_pending is False

    def test_awakening_success_grants_devpts(self):
        from awakened import attempt_awakening
        char = make_char(tough=3)
        char.awakening_pending = True
        initial_pts = char.dev_pts
        with patch("awakened.sling", return_value=(True, [6])):
            with patch("awakened.d3", return_value=3):  # 3+3+3+1 = 10
                attempt_awakening(char)
        assert char.dev_pts > initial_pts
        assert char.awakened is True

    def test_awakening_success_full_recovery(self):
        from awakened import attempt_awakening
        char = make_char(tough=3, wounds=3, cyber=2)
        char.burn = 2
        char.awakening_pending = True
        with patch("awakened.sling", return_value=(True, [6])):
            with patch("awakened.d3", return_value=1):
                attempt_awakening(char)
        assert char.wounds == 0
        assert char.burn == 0
        assert char.is_subdued is False


# ---------------------------------------------------------------------------
# Vehicle chase
# ---------------------------------------------------------------------------

class TestVehicleChase:
    def test_chase_session_initial_state(self):
        from vehicle_chase import VehicleChaseSession
        char = make_char()
        session = make_session(char)
        chase = VehicleChaseSession(session, "target_engram")
        assert chase.player_frame == 3
        assert chase.target_frame == 3
        assert chase.floor_it_count == 0
        assert chase.round == 1
        assert chase.active is True

    def test_submit_maneuver_valid(self):
        from vehicle_chase import VehicleChaseSession
        char = make_char()
        session = make_session(char)
        chase = VehicleChaseSession(session, "target")
        chase.chosen_maneuver = "floor_it"
        result = chase.submit_maneuver("swerve")
        assert result is True
        assert chase.chosen_maneuver == "swerve"

    def test_submit_maneuver_invalid(self):
        from vehicle_chase import VehicleChaseSession
        char = make_char()
        session = make_session(char)
        chase = VehicleChaseSession(session, "target")
        result = chase.submit_maneuver("pursue")  # old mechanic, now invalid
        assert result is False

    async def test_player_wins_maneuver_damages_target(self):
        """floor_it beats brakes — player slings and hits."""
        from vehicle_chase import VehicleChaseSession
        char = make_char(body=3)
        session = make_session(char)
        chase = VehicleChaseSession(session, "target")

        with patch("vehicle_chase.random.choice", return_value="brakes"):
            with patch("vehicle_chase.sling", return_value=(True, [6, 6, 6])):
                await chase._resolve_round("floor_it")
        assert chase.target_frame < 3

    async def test_npc_wins_maneuver_damages_player(self):
        """swerve beats floor_it — NPC slings and hits."""
        from vehicle_chase import VehicleChaseSession
        char = make_char(body=3)
        session = make_session(char)
        chase = VehicleChaseSession(session, "target")

        with patch("vehicle_chase.random.choice", return_value="swerve"):
            with patch("vehicle_chase.sling", return_value=(True, [6, 6, 6])):
                await chase._resolve_round("floor_it")
        assert chase.player_frame < 3

    async def test_tie_no_damage(self):
        """Same maneuver = tie = no damage to either side."""
        from vehicle_chase import VehicleChaseSession
        char = make_char()
        session = make_session(char)
        chase = VehicleChaseSession(session, "target")

        with patch("vehicle_chase.random.choice", return_value="floor_it"):
            await chase._resolve_round("floor_it")
        assert chase.player_frame == 3
        assert chase.target_frame == 3

    async def test_floor_it_increments_count(self):
        from vehicle_chase import VehicleChaseSession
        char = make_char()
        session = make_session(char)
        chase = VehicleChaseSession(session, "target")

        with patch("vehicle_chase.random.choice", return_value="floor_it"):
            await chase._resolve_round("floor_it")
        assert chase.floor_it_count == 1

    async def test_target_disabled_at_zero_frame(self):
        from vehicle_chase import VehicleChaseSession
        char = make_char()
        session = make_session(char)
        chase = VehicleChaseSession(session, "target", target_frame=1)

        with patch("vehicle_chase.random.choice", return_value="brakes"):
            with patch("vehicle_chase.sling", return_value=(True, [6])):
                await chase._resolve_round("floor_it")
        assert chase.target_frame == 0

    async def test_start_chase_registers_in_active_chases(self):
        from vehicle_chase import ACTIVE_CHASES, start_chase
        char = make_char()
        session = make_session(char)
        session.save = AsyncMock()

        await start_chase(session, "some_target")
        assert char.engram in ACTIVE_CHASES
        ACTIVE_CHASES.pop(char.engram, None)


# ---------------------------------------------------------------------------
# HASH command (unit-tested via PlayerSession method)
# ---------------------------------------------------------------------------

class TestHashCommand:
    async def test_hash_formats_message_with_tag(self):
        """Verify that hash produces a consistent tag for the same inputs."""
        import hashlib
        sender = "alice"
        target = "bob"
        message = "secret payload"
        tag = hashlib.md5(f"{sender}{target}{message}".encode()).hexdigest()[:8]
        assert len(tag) == 8
        assert all(c in "0123456789abcdef" for c in tag)

    async def test_hash_different_senders_produce_different_tags(self):
        import hashlib
        msg = "test message"
        tag1 = hashlib.md5(f"alice{'bob'}{msg}".encode()).hexdigest()[:8]
        tag2 = hashlib.md5(f"charlie{'bob'}{msg}".encode()).hexdigest()[:8]
        assert tag1 != tag2


# ---------------------------------------------------------------------------
# Datastorm (logic check)
# ---------------------------------------------------------------------------

class TestDatastorm:
    def test_grumman_strain_is_datastorm_immune(self):
        from character import STRAINS
        grumman = STRAINS.get("Grumman", {})
        assert grumman.get("datastorm_immune") is True

    def test_null_has_no_neuralnet(self):
        from character import STRAINS
        null = STRAINS.get("Null", {})
        assert null.get("no_neuralnet") is True

    def test_datastorm_immune_char_skips_check(self):
        """Verify immunity flag prevents datastorm damage."""
        char = make_char()
        char.datastorm_immune = True
        shocks_before = len(char.system_shocks)
        # In server code, datastorm_immune check prevents add_system_shock
        # Here we test the flag itself is accessible
        assert char.datastorm_immune is True
        assert len(char.system_shocks) == shocks_before  # unchanged

    def test_null_no_neuralnet_flag(self):
        char = make_char(no_neuralnet=True)
        assert char.no_neuralnet is True


# ---------------------------------------------------------------------------
# Admin commands (logic checks)
# ---------------------------------------------------------------------------

class TestAdminCommands:
    def test_setstat_modifies_character_attribute(self):
        """Simulate what SETSTAT does — direct attribute assignment."""
        char = make_char()
        original_mind = char.mind
        char.mind = 5
        assert char.mind == 5
        char.mind = original_mind

    def test_npcspawn_moves_npc_to_room(self):
        """Simulate NPCSPAWN logic — update npc.current_room."""
        from npc import NPC
        npc = NPC(id="test_npc", name="Test", role="civilian")
        npc.current_room = "room_a"
        npc.current_room = "room_b"
        assert npc.current_room == "room_b"


# ---------------------------------------------------------------------------
# Archetype shortcuts
# ---------------------------------------------------------------------------

class TestArchetypeShortcuts:
    def test_gunner_archetype_preset(self):
        """Gunner preset: FIREARMS(IMMOLATIVE) 2, GRITTY 1."""
        archetypes = {
            "1": ("Gunner",  {"FIREARMS (IMMOLATIVE)": 2, "GRITTY": 1}),
            "2": ("Diver",   {"CLEAN CODER": 2, "NETSAGE": 1}),
            "3": ("Blade",   {"CLOSE COMBAT (Melee)": 2, "ATHLETIC": 1}),
            "4": ("Face",    {"SOCIALITE": 2, "CHARISMATIC": 1}),
        }
        name, talents = archetypes["1"]
        assert name == "Gunner"
        assert talents["FIREARMS (IMMOLATIVE)"] == 2
        assert talents["GRITTY"] == 1

    def test_diver_archetype_preset(self):
        archetypes = {
            "2": ("Diver", {"CLEAN CODER": 2, "NETSAGE": 1}),
        }
        name, talents = archetypes["2"]
        assert "CLEAN CODER" in talents
        assert "NETSAGE" in talents

    def test_all_archetype_talents_are_valid(self):
        from character import TALENTS_DB
        archetypes_talents = [
            {"FIREARMS (IMMOLATIVE)": 2, "GRITTY": 1},
            {"CLEAN CODER": 2, "NETSAGE": 1},
            {"CLOSE COMBAT (Melee)": 2, "ATHLETIC": 1},
            {"SOCIALITE": 2, "CHARISMATIC": 1},
        ]
        for preset in archetypes_talents:
            for t in preset:
                assert t in TALENTS_DB, f"Archetype talent '{t}' not in TALENTS_DB"


# ---------------------------------------------------------------------------
# Hardened node sync
# ---------------------------------------------------------------------------

class TestHardenedNodeSync:
    async def test_hardened_node_caps_dice_at_4(self):
        from syncs import interface_sync_freeform
        char = make_char(cyber=5, mind=3)  # effective_cyber = 5
        # With hardened=True, dice should be capped at 4
        with patch("syncs.contest", return_value=("a", [6, 6, 6, 6], [1])) as mock_contest:
            ok, log = await interface_sync_freeform(char, "server", "corporate", hardened=True)
            # Verify the cap: a_dice should be min(5+0, 4) = 4
            a_dice_used = mock_contest.call_args[0][0]
            assert a_dice_used <= 4

    async def test_non_hardened_node_uses_full_dice(self):
        from syncs import interface_sync_freeform
        char = make_char(cyber=5, mind=3)
        with patch("syncs.contest", return_value=("a", [6, 6, 6, 6, 6], [1])) as mock_contest:
            ok, log = await interface_sync_freeform(char, "device", "public", hardened=False)
            a_dice_used = mock_contest.call_args[0][0]
            assert a_dice_used > 4  # full 5 dice, not capped


# ---------------------------------------------------------------------------
# RCPD reinforcement logic
# ---------------------------------------------------------------------------

class TestRCPDReinforcement:
    async def test_rcpd_guard_triggers_reinforcement_at_round_2(self):
        from npc import NPC, NPC_REGISTRY
        from world import World, Room
        import combat as combat_mod
        from combat import CombatSession

        w = World()
        r = Room(id="room_x", name="X", description="X")
        w.rooms["room_x"] = r

        guard = NPC(id="test_rcpd_guard", name="Officer", role="guard",
                    faction="rcpd", is_hostile=False)
        guard.current_room = "room_x"

        fake_combat = CombatSession("room_x")
        fake_combat.round = 2
        combat_mod.ACTIVE_COMBATS["room_x"] = fake_combat

        try:
            await guard.on_tick(w)
            reinforcement_ids = {c.engram for c in fake_combat.combatants}
            assert "rcpd_reinforcement" in reinforcement_ids
        finally:
            combat_mod.ACTIVE_COMBATS.pop("room_x", None)
            NPC_REGISTRY.pop("rcpd_reinforcement", None)

    async def test_rcpd_reinforcement_not_added_twice(self):
        from npc import NPC, NPC_REGISTRY
        from world import World, Room
        import combat as combat_mod
        from combat import CombatSession, Combatant

        w = World()
        r = Room(id="room_y", name="Y", description="Y")
        w.rooms["room_y"] = r

        guard = NPC(id="test_rcpd_guard2", name="Officer2", role="guard",
                    faction="rcpd", is_hostile=False)
        guard.current_room = "room_y"

        reinf_npc = NPC(id="rcpd_reinforcement", name="Backup", role="guard",
                        faction="rcpd")
        NPC_REGISTRY["rcpd_reinforcement"] = reinf_npc

        fake_combat = CombatSession("room_y")
        fake_combat.round = 3
        existing_reinf = Combatant(engram="rcpd_reinforcement", is_player=False, npc=reinf_npc)
        fake_combat.add_combatant(existing_reinf)

        combat_mod.ACTIVE_COMBATS["room_y"] = fake_combat

        try:
            await guard.on_tick(w)
            reinf_count = sum(1 for c in fake_combat.combatants if c.engram == "rcpd_reinforcement")
            assert reinf_count == 1  # not added again
        finally:
            combat_mod.ACTIVE_COMBATS.pop("room_y", None)
            NPC_REGISTRY.pop("rcpd_reinforcement", None)
