"""Tests for economy — Phase 7."""
from unittest.mock import patch
import pytest
from character import Character
from items import Item, ItemType, DamageType, clone
import economy


def make_char(**kwargs) -> Character:
    defaults = dict(engram="econ_test", mind=2, soul=2, body=2,
                    cyber=2, tough=2, knack_max=2, knack=2,
                    unicreds=1000, lifestyle="Squalor")
    defaults.update(kwargs)
    return Character(**defaults)


class TestTransfer:
    def test_valid_transfer(self):
        sender = make_char(unicreds=500)
        receiver = make_char(engram="recv", unicreds=100)
        ok, msg = economy.transfer(sender, receiver, 200)
        assert ok is True
        assert sender.unicreds == 300
        assert receiver.unicreds == 300

    def test_insufficient_funds(self):
        sender = make_char(unicreds=50)
        receiver = make_char(engram="recv2", unicreds=0)
        ok, msg = economy.transfer(sender, receiver, 100)
        assert ok is False
        assert sender.unicreds == 50

    def test_zero_amount_rejected(self):
        sender = make_char(unicreds=500)
        receiver = make_char(engram="recv3", unicreds=0)
        ok, _ = economy.transfer(sender, receiver, 0)
        assert ok is False

    def test_negative_amount_rejected(self):
        sender = make_char(unicreds=500)
        receiver = make_char(engram="recv4", unicreds=0)
        ok, _ = economy.transfer(sender, receiver, -50)
        assert ok is False


class TestSellValue:
    def test_regular_item_half_price(self):
        item = Item(id="x", name="X", item_type=ItemType.WEAPON, value=400)
        assert economy.sell_value(item) == 200

    def test_vehicle_tenth_price(self):
        item = Item(id="v", name="V", item_type=ItemType.VEHICLE, value=10000)
        assert economy.sell_value(item) == 1000

    def test_odd_value_rounds_down(self):
        item = Item(id="y", name="Y", item_type=ItemType.BOOSTER, value=101)
        assert economy.sell_value(item) == 50


class TestCanEquipItem:
    def test_can_equip_when_wt_allows(self):
        char = make_char(body=3)  # equip_wt = 3
        item = Item(id="a", name="A", item_type=ItemType.WEAPON, wt=2)
        ok, reason = economy.can_equip_item(char, item)
        assert ok is True

    def test_cannot_equip_when_over_limit(self):
        char = make_char(body=2)  # equip_wt = 2
        char.equipped_armor = Item(id="b", name="B", item_type=ItemType.ARMOR,
                                   wt=2, armor_val=1).to_dict()
        item = Item(id="c", name="C", item_type=ItemType.WEAPON, wt=1)
        ok, reason = economy.can_equip_item(char, item)
        assert ok is False
        assert reason

    def test_equip_wt_bonus_from_strain(self):
        char = make_char(body=2, equip_wt_bonus=1)  # equip_wt = 3
        item = Item(id="d", name="D", item_type=ItemType.WEAPON, wt=3)
        ok, _ = economy.can_equip_item(char, item)
        assert ok is True


class TestPayUpkeep:
    def test_pays_lifestyle_cost(self):
        char = make_char(unicreds=500, lifestyle="Squalor")  # upkeep = 80
        paid, warnings = economy.pay_upkeep(char)
        assert paid == 80
        assert char.unicreds == 420

    def test_nomad_no_upkeep(self):
        char = make_char(unicreds=500, lifestyle="Nomad")
        paid, _ = economy.pay_upkeep(char)
        assert paid == 0
        assert char.unicreds == 500

    def test_warning_when_cannot_afford(self):
        char = make_char(unicreds=20, lifestyle="Middle")  # upkeep = 150
        paid, warnings = economy.pay_upkeep(char)
        assert len(warnings) > 0
        assert char.unicreds == 0

    def test_weapon_upkeep_included(self):
        char = make_char(unicreds=500, lifestyle="Nomad")
        weapon = Item(id="w", name="W", item_type=ItemType.WEAPON, wt=1, upkeep=50)
        char.equipped_weapons = [weapon.to_dict()]
        paid, _ = economy.pay_upkeep(char)
        assert paid == 50


class TestPassiveIncome:
    def test_no_talent_returns_zero(self):
        char = make_char()
        assert economy.apply_passive_income(char) == 0

    def test_rank_1_gives_50(self):
        char = make_char()
        char.talents["PASSIVE INCOME"] = 1
        assert economy.apply_passive_income(char) == 50

    def test_rank_3_gives_150(self):
        char = make_char()
        char.talents["PASSIVE INCOME"] = 3
        assert economy.apply_passive_income(char) == 150


class TestInvestor:
    def test_no_talent_returns_zero(self):
        char = make_char()
        delta, msg = economy.apply_investor(char)
        assert delta == 0
        assert msg == ""

    def test_bad_roll_loses_100(self):
        char = make_char(unicreds=500)
        char.talents["INVESTOR"] = 1
        with patch("dice.d3", return_value=1):
            delta, msg = economy.apply_investor(char)
        assert delta == -100
        assert char.unicreds == 400

    def test_good_roll_gains_rank_times_200(self):
        char = make_char(unicreds=500)
        char.talents["INVESTOR"] = 2
        with patch("dice.d3", return_value=2):
            delta, msg = economy.apply_investor(char)
        assert delta == 400
        assert char.unicreds == 900
