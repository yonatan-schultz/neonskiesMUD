"""Tests for item catalog — Phase 1 / Phase 7."""
import pytest
from items import (
    load_catalog, get, clone, all_items, by_type,
    Item, ItemType, DamageType,
)


class TestCatalog:
    def test_catalog_non_empty(self):
        assert len(all_items()) > 0

    def test_weapons_present(self):
        weapons = by_type(ItemType.WEAPON)
        assert len(weapons) > 0
        ids = {w.id for w in weapons}
        assert "combat_knife" in ids or any("knife" in i for i in ids)

    def test_armor_present(self):
        assert len(by_type(ItemType.ARMOR)) > 0

    def test_boosters_present(self):
        boosters = by_type(ItemType.BOOSTER)
        assert len(boosters) > 0
        ids = {b.id for b in boosters}
        assert "kickstart" in ids

    def test_cyphers_present(self):
        cyphers = by_type(ItemType.CYPHER)
        ids = {c.id for c in cyphers}
        expected = {"rootkit", "powershell", "endsub", "coldboot", "bitflip", "mindlance", "battlemacro", "biosflash", "nodejump"}
        assert expected.issubset(ids)

    def test_biografts_present(self):
        grafts = by_type(ItemType.BIOGRAFT)
        assert len(grafts) >= 30
        ids = {g.id for g in grafts}
        assert "subdermal_plate" in ids
        assert "neural_amp" in ids
        # New grafts
        assert "adrenadendrites" in ids
        assert "watchdog_servo" in ids
        assert "neuraldeck_warrior" in ids

    def test_get_known_item(self):
        item = get("kickstart")
        assert item is not None
        assert item.item_type == ItemType.BOOSTER

    def test_get_unknown_returns_none(self):
        assert get("nonexistent_item_xyz") is None


class TestClone:
    def test_clone_returns_copy(self):
        a = clone("kickstart")
        b = clone("kickstart")
        assert a is not b

    def test_clone_is_independent(self):
        a = clone("kickstart")
        a.quantity = 99
        b = clone("kickstart")
        assert b.quantity != 99

    def test_clone_unknown_returns_none(self):
        assert clone("no_such_item") is None


class TestItemSerialization:
    def test_weapon_roundtrip(self):
        w = get("combat_knife")
        assert w is not None
        d = w.to_dict()
        w2 = Item.from_dict(d)
        assert w2.id == w.id
        assert w2.item_type == ItemType.WEAPON
        assert w2.damage_types == w.damage_types

    def test_armor_roundtrip(self):
        armors = by_type(ItemType.ARMOR)
        a = armors[0]
        d = a.to_dict()
        a2 = Item.from_dict(d)
        assert a2.armor_val == a.armor_val

    def test_cypher_roundtrip(self):
        c = get("rootkit")
        d = c.to_dict()
        c2 = Item.from_dict(d)
        assert c2.cypher_dice_bonus == c.cypher_dice_bonus


class TestShortDesc:
    def test_weapon_short_desc(self):
        w = get("combat_knife")
        desc = w.short_desc()
        assert "DMG" in desc
        assert "AP" in desc

    def test_armor_short_desc(self):
        armors = by_type(ItemType.ARMOR)
        desc = armors[0].short_desc()
        assert "armor" in desc.lower()

    def test_booster_short_desc_shows_quantity(self):
        b = clone("kickstart")
        desc = b.short_desc()
        assert "x" in desc


class TestItemFields:
    def test_all_weapons_have_damage_type(self):
        for w in by_type(ItemType.WEAPON):
            assert len(w.damage_types) > 0, f"{w.id} has no damage type"

    def test_all_items_have_positive_value(self):
        for item in all_items():
            if item.item_type not in (ItemType.CODE_SLAB, ItemType.HASH):
                assert item.value >= 0, f"{item.id} has negative value"

    def test_cyphers_have_effect_text(self):
        for c in by_type(ItemType.CYPHER):
            assert c.cypher_effect, f"Cypher {c.id} has no effect text"

    def test_biografts_have_effect_text(self):
        for g in by_type(ItemType.BIOGRAFT):
            assert g.biograft_effect, f"Biograft {g.id} has no effect text"
