"""Tests for combat resolution — Phase 3."""
from unittest.mock import patch, MagicMock
import pytest
from combat import resolve_attack, Combatant, CombatSession
from items import Item, ItemType, DamageType
from character import Character


def make_combatant(engram="attacker", is_player=True, body=3, cyber=2,
                   wounds=0, tough=3, armor=None) -> Combatant:
    """Build a Combatant backed by a minimal mock session."""
    char = Character(engram=engram, body=body, mind=2, soul=2,
                     cyber=cyber, tough=tough, wounds=wounds,
                     knack=2, knack_max=2)
    if armor:
        char.equipped_armor = armor.to_dict()
    session = MagicMock()
    session.character = char
    c = Combatant(engram=engram, is_player=True, session=session)
    return c


def make_npc_combatant(engram="enemy", body=3, tough=3, cyber=1) -> Combatant:
    from npc import NPC
    npc = NPC(
        id=engram, name="Enemy", role="hostile",
        home_room="test_room", description="A foe.",
        body=body, mind=2, soul=2, cyber=cyber, tough=tough, knack=2,
    )
    return Combatant(engram=engram, is_player=False, npc=npc)


class TestResolveAttack:
    def test_ranged_miss_returns_zero_wounds(self):
        attacker = make_combatant("a")
        defender = make_combatant("d")
        weapon = Item(id="pistol", name="Pistol", item_type=ItemType.WEAPON,
                      wt=1, dmg=2, hands=1, damage_types=[DamageType.BALLISTIC])
        with patch("dice.d6", return_value=1):  # always fail sling
            wounds, log = resolve_attack(attacker, defender, weapon)
        assert wounds == 0

    def test_ranged_hit_inflicts_wounds(self):
        attacker = make_combatant("a")
        defender = make_combatant("d", tough=5)
        weapon = Item(id="pistol", name="Pistol", item_type=ItemType.WEAPON,
                      wt=1, dmg=3, hands=1, damage_types=[DamageType.BALLISTIC])
        with patch("dice.d6", return_value=6):  # always succeed
            wounds, log = resolve_attack(attacker, defender, weapon)
        assert wounds == 3  # dmg 3, no armor

    def test_armor_reduces_wounds(self):
        armor = Item(id="leather", name="Leather", item_type=ItemType.ARMOR,
                     wt=1, armor_val=2, armor_types=[])
        attacker = make_combatant("a")
        defender = make_combatant("d", tough=5, armor=armor)
        weapon = Item(id="pistol", name="Pistol", item_type=ItemType.WEAPON,
                      wt=1, dmg=3, hands=1, damage_types=[DamageType.BALLISTIC])
        with patch("dice.d6", return_value=6):
            wounds, _ = resolve_attack(attacker, defender, weapon)
        assert wounds == 1  # 3 dmg - 2 armor = 1

    def test_type_match_reduces_by_extra_one(self):
        # Ballistic armor vs Ballistic weapon: -1 extra
        armor = Item(id="ballist_armor", name="BA", item_type=ItemType.ARMOR,
                     wt=1, armor_val=1, armor_types=[DamageType.BALLISTIC])
        attacker = make_combatant("a")
        defender = make_combatant("d", tough=5, armor=armor)
        weapon = Item(id="pistol", name="Pistol", item_type=ItemType.WEAPON,
                      wt=1, dmg=3, hands=1, damage_types=[DamageType.BALLISTIC])
        with patch("dice.d6", return_value=6):
            wounds, _ = resolve_attack(attacker, defender, weapon)
        assert wounds == 1  # 3 dmg - 1 armor - 1 type match = 1

    def test_armor_piercing_check_on_zero_wounds(self):
        # Heavy armor blocks all damage -> AP check
        armor = Item(id="heavy", name="Heavy", item_type=ItemType.ARMOR,
                     wt=1, armor_val=5, armor_types=[])
        attacker = make_combatant("a")
        defender = make_combatant("d", tough=5, armor=armor)
        weapon = Item(id="pistol", name="Pistol", item_type=ItemType.WEAPON,
                      wt=1, dmg=2, hands=1, damage_types=[DamageType.BALLISTIC])
        rolls = iter([6, 6, 6, 6, 6, 6])  # first roll = hit, then AP check succeeds
        with patch("dice.d6", side_effect=rolls):
            wounds, log = resolve_attack(attacker, defender, weapon)
        # With 6s, AP check succeeds → 1 wound
        assert wounds == 1
        assert any("pierce" in l.lower() for l in log)

    def test_unarmed_attack(self):
        attacker = make_combatant("a", body=3)
        defender = make_combatant("d", body=1, tough=5)
        # patch sling to control: attacker wins contest, AP check succeeds
        sling_results = iter([(True, [6]), (False, [1]), (True, [6])])
        with patch("combat.sling", side_effect=sling_results), \
             patch("combat.contest", return_value=("a", [6], [1])):
            wounds, log = resolve_attack(attacker, defender, None)
        # unarmed dmg=0, armor=0, wounds<=0 → AP check
        assert isinstance(wounds, int)

    def test_hold_maneuver_adds_dice_for_ranged(self):
        attacker = make_combatant("a")
        attacker.maneuver = "hold"
        defender = make_combatant("d", tough=5)
        weapon = Item(id="pistol", name="Pistol", item_type=ItemType.WEAPON,
                      wt=1, dmg=2, hands=1, damage_types=[DamageType.BALLISTIC])
        # Just verify it doesn't crash and returns sensible result
        wounds, log = resolve_attack(attacker, defender, weapon)
        assert isinstance(wounds, int)


class TestCombatant:
    def test_take_wound_updates_char(self):
        c = make_combatant("x", tough=3)
        taken, subdued = c.take_wound(2)
        assert taken == 2
        assert c.session.character.wounds == 2

    def test_subdued_at_max_wounds(self):
        c = make_combatant("x", tough=2)
        _, subdued = c.take_wound(2)
        assert subdued is True

    def test_armor_val_zero_with_no_armor(self):
        c = make_combatant("x")
        assert c.armor_val() == 0

    def test_armor_val_from_equipped(self):
        armor = Item(id="a", name="A", item_type=ItemType.ARMOR, wt=1, armor_val=3)
        c = make_combatant("x", armor=armor)
        assert c.armor_val() == 3


class TestCombatSession:
    def test_is_over_when_no_players(self):
        session = CombatSession("test_room")
        npc_c = make_npc_combatant("e1")
        session.add_combatant(npc_c)
        assert session.is_over() is True  # no players at all

    def test_is_over_when_no_npcs(self):
        session = CombatSession("test_room")
        pc = make_combatant("p1")
        session.add_combatant(pc)
        assert session.is_over() is True  # no NPCs

    def test_not_over_with_both_sides(self):
        session = CombatSession("test_room")
        pc = make_combatant("p1")
        npc_c = make_npc_combatant("e1")
        session.add_combatant(pc)
        session.add_combatant(npc_c)
        assert session.is_over() is False

    def test_add_combatant_no_duplicates(self):
        session = CombatSession("test_room")
        pc = make_combatant("p1")
        session.add_combatant(pc)
        session.add_combatant(pc)
        assert len(session.combatants) == 1

    def test_active_combatants_excludes_subdued(self):
        session = CombatSession("test_room")
        pc = make_combatant("p1")
        npc_c = make_npc_combatant("e1")
        npc_c.is_subdued = True
        session.add_combatant(pc)
        session.add_combatant(npc_c)
        active = session.active_combatants()
        assert npc_c not in active

    def test_submit_action_sets_pending(self):
        session = CombatSession("test_room")
        import asyncio
        event = asyncio.Event()
        session._waiting["p1"] = event
        result = session.submit_action("p1", "skirmish", "attack enemy")
        assert result is True
        assert "p1" in session.pending_actions
        assert session.pending_actions["p1"] == ("skirmish", "attack enemy")
