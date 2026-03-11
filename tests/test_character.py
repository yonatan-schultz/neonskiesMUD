"""Tests for Character model — Phase 2."""
import pytest
from character import Character, STRAINS, LIFESTYLES, TALENTS_DB
from items import Item, ItemType, DamageType


def make_char(**kwargs) -> Character:
    defaults = dict(engram="runner", mind=3, soul=3, body=3,
                    cyber=3, tough=3, knack_max=3, knack=3)
    defaults.update(kwargs)
    return Character(**defaults)


class TestPillarScore:
    def test_base_score_returned_with_no_shocks(self):
        c = make_char(mind=4)
        assert c.pillar_score("mind") == 4

    def test_each_shock_reduces_score(self):
        c = make_char(mind=3)
        c.system_shocks = ["Mind", "Mind"]
        assert c.pillar_score("mind") == 1

    def test_shock_does_not_reduce_other_pillars(self):
        c = make_char(body=3, mind=3)
        c.system_shocks = ["Body"]
        assert c.pillar_score("mind") == 3

    def test_score_floors_at_zero(self):
        c = make_char(body=2)
        c.system_shocks = ["Body", "Body", "Body"]
        assert c.pillar_score("body") == 0


class TestEffectiveCyber:
    def test_no_burn_equals_cyber(self):
        c = make_char(cyber=4, burn=0)
        assert c.effective_cyber == 4

    def test_burn_reduces_effective(self):
        c = make_char(cyber=4, burn=2)
        assert c.effective_cyber == 2

    def test_floors_at_zero(self):
        c = make_char(cyber=2, burn=5)
        assert c.effective_cyber == 0


class TestWounds:
    def test_take_wound_increments_wounds(self):
        c = make_char(tough=3, wounds=0)
        taken = c.take_wound(1)
        assert taken == 1
        assert c.wounds == 1

    def test_take_wound_caps_at_tough(self):
        c = make_char(tough=3, wounds=2)
        taken = c.take_wound(5)
        assert taken == 1
        assert c.wounds == 3

    def test_subdued_when_wounds_equal_tough(self):
        c = make_char(tough=3)
        c.take_wound(3)
        assert c.is_subdued is True

    def test_not_subdued_below_tough(self):
        c = make_char(tough=3)
        c.take_wound(2)
        assert c.is_subdued is False

    def test_heal_wound_decrements(self):
        c = make_char(tough=3, wounds=2)
        healed = c.heal_wound(1)
        assert healed == 1
        assert c.wounds == 1

    def test_heal_wound_cannot_go_negative(self):
        c = make_char(wounds=0)
        healed = c.heal_wound(5)
        assert healed == 0
        assert c.wounds == 0

    def test_heal_clears_subdued(self):
        c = make_char(tough=3, wounds=3, is_subdued=True)
        c.heal_wound(1)
        assert c.is_subdued is False


class TestBurn:
    def test_take_burn_increments(self):
        c = make_char(cyber=3, burn=0)
        taken = c.take_burn(2)
        assert taken == 2
        assert c.burn == 2

    def test_burn_caps_at_cyber(self):
        c = make_char(cyber=3, burn=2)
        taken = c.take_burn(5)
        assert taken == 1
        assert c.burn == 3

    def test_null_cannot_take_burn(self):
        c = make_char(cyber=3, no_neuralnet=True)
        taken = c.take_burn(3)
        assert taken == 0
        assert c.burn == 0

    def test_heal_burn(self):
        c = make_char(cyber=3, burn=3)
        healed = c.heal_burn(2)
        assert healed == 2
        assert c.burn == 1


class TestSystemShocks:
    def test_add_specific_shock(self):
        c = make_char()
        result = c.add_system_shock("Mind")
        assert result == "Mind"
        assert "Mind" in c.system_shocks

    def test_remove_specific_shock(self):
        c = make_char()
        c.system_shocks = ["Mind", "Body"]
        ok = c.remove_system_shock("Mind")
        assert ok is True
        assert "Mind" not in c.system_shocks

    def test_remove_first_shock_when_none_specified(self):
        c = make_char()
        c.system_shocks = ["Body", "Mind"]
        c.remove_system_shock()
        assert c.system_shocks == ["Mind"]

    def test_remove_returns_false_when_none(self):
        c = make_char()
        assert c.remove_system_shock() is False


class TestFullHeal:
    def test_clears_all_damage(self):
        c = make_char(tough=3, cyber=3)
        c.wounds = 2
        c.burn = 2
        c.system_shocks = ["Body"]
        c.is_subdued = True
        c.deus_ex = False
        c.knack = 0
        c.full_heal()
        assert c.wounds == 0
        assert c.burn == 0
        assert c.system_shocks == []
        assert c.is_subdued is False
        assert c.deus_ex is True
        assert c.knack == c.knack_max


class TestInventory:
    def make_item(self, name="Knife", id_="combat_knife"):
        return Item(id=id_, name=name, item_type=ItemType.WEAPON,
                    wt=1, dmg=2, damage_types=[DamageType.MELEE])

    def test_add_and_find_item(self):
        c = make_char()
        item = self.make_item()
        c.add_item(item)
        found = c.find_item("Knife")
        assert found is not None
        assert found.id == "combat_knife"

    def test_find_item_by_prefix(self):
        c = make_char()
        item = self.make_item(name="Street Pistol", id_="street_pistol")
        c.add_item(item)
        found = c.find_item("street")
        assert found is not None

    def test_find_item_missing_returns_none(self):
        c = make_char()
        assert c.find_item("nonexistent") is None

    def test_remove_item(self):
        c = make_char()
        item = self.make_item()
        c.add_item(item)
        removed = c.remove_item("combat_knife")
        assert removed is True
        assert c.find_item("Knife") is None

    def test_can_equip_within_wt(self):
        c = make_char(body=3)  # equip_wt = 3
        item = Item(id="x", name="X", item_type=ItemType.WEAPON, wt=2)
        assert c.can_equip(item) is True

    def test_cannot_equip_over_wt(self):
        c = make_char(body=2)  # equip_wt = 2
        # First equip uses wt=2
        c.equipped_armor = Item(id="a", name="A", item_type=ItemType.ARMOR,
                                wt=2, armor_val=1).to_dict()
        item = Item(id="b", name="B", item_type=ItemType.WEAPON, wt=1)
        assert c.can_equip(item) is False


class TestSerialization:
    def test_roundtrip(self):
        c = make_char()
        c.wounds = 1
        c.burn = 1
        c.system_shocks = ["Body"]
        c.talents = {"GRITTY": 2}
        d = c.to_dict()
        c2 = Character.from_dict(d)
        assert c2.engram == c.engram
        assert c2.wounds == 1
        assert c2.burn == 1
        assert c2.system_shocks == ["Body"]
        assert c2.talents == {"GRITTY": 2}


class TestStrains:
    def test_all_strains_present(self):
        expected = {"Eurasia", "DeepBlue", "Delta-K", "Gen-31", "Grumman", "Null", "Skora"}
        assert set(STRAINS.keys()) == expected

    def test_null_has_no_neuralnet(self):
        assert STRAINS["Null"]["no_neuralnet"] is True

    def test_skora_gives_soul_bonus(self):
        assert STRAINS["Skora"]["soul"] == 1


class TestTalents:
    def test_all_plan_talents_present(self):
        required = {
            "CLEAN CODER", "NETSAGE", "GRITTY", "CLOSE COMBAT (Melee)",
            "FIREARMS (IMMOLATIVE)", "INVESTOR", "SCAVENGER", "IN THE ZONE",
        }
        for t in required:
            assert t in TALENTS_DB, f"Talent {t!r} missing from TALENTS_DB"

    def test_talent_rank_zero_by_default(self):
        c = make_char()
        assert c.talent_rank("GRITTY") == 0

    def test_talent_rank_returns_stored_value(self):
        c = make_char()
        c.talents["GRITTY"] = 3
        assert c.talent_rank("GRITTY") == 3
