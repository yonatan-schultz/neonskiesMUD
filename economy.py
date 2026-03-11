"""Economy helpers — transactions, upkeep, encumbrance."""

from __future__ import annotations
from typing import TYPE_CHECKING
import items as items_mod

if TYPE_CHECKING:
    from character import Character


def transfer(sender: "Character", receiver: "Character", amount: int) -> tuple[bool, str]:
    if amount <= 0:
        return False, "Amount must be positive."
    if sender.unicreds < amount:
        return False, f"You only have U{sender.unicreds}."
    sender.unicreds -= amount
    receiver.unicreds += amount
    return True, f"Transferred U{amount}. You now have U{sender.unicreds}."


def pay_upkeep(char: "Character") -> tuple[int, list[str]]:
    """Deduct lifestyle + weapon + vehicle upkeep. Returns (total_paid, warnings)."""
    from character import LIFESTYLES
    warnings: list[str] = []

    lifestyle_cost = LIFESTYLES.get(char.lifestyle, {}).get("upkeep", 0)
    lifestyle_cost = max(0, lifestyle_cost - apply_passive_income(char))
    weapon_cost = sum(
        items_mod.Item.from_dict(w).upkeep
        for w in char.equipped_weapons
    )
    armor_cost = items_mod.Item.from_dict(char.equipped_armor).upkeep if char.equipped_armor else 0
    total = lifestyle_cost + weapon_cost + armor_cost

    if char.unicreds < total:
        warnings.append(
            f"Cannot afford upkeep (U{total}). You have U{char.unicreds}. Some items become unavailable."
        )
        # In a real implementation, degrade equipment
        total = char.unicreds  # pay what you can

    char.unicreds -= total
    return total, warnings


def sell_value(item: items_mod.Item, char: "Character | None" = None) -> int:
    """Sell price: vehicles = tenth value. Others: HAGGLER rolls Sling[Ranks×Soul]
    for full price on success, quarter price on fail. Default = half price."""
    if item.item_type == items_mod.ItemType.VEHICLE:
        return item.value // 10
    if char is not None:
        rank = char.talent_rank("HAGGLER")
        if rank > 0:
            from dice import sling
            pool = rank * char.pillar_score("soul")
            ok, _ = sling(pool)
            return item.value if ok else item.value // 4
    return item.value // 2


def equip_wt_used(char: "Character") -> int:
    wt = 0
    if char.equipped_armor:
        wt += items_mod.Item.from_dict(char.equipped_armor).wt
    for w in char.equipped_weapons:
        wt += items_mod.Item.from_dict(w).wt
    return wt


def can_equip_item(char: "Character", item: items_mod.Item) -> tuple[bool, str]:
    current = equip_wt_used(char)
    if current + item.wt > char.equip_wt:
        return False, f"EquipWT full ({current}/{char.equip_wt}). Unequip something first."
    return True, ""


def apply_passive_income(char: "Character") -> int:
    rank = char.talent_rank("PASSIVE INCOME")
    discount = rank * 50
    return discount


def apply_investor(char: "Character") -> tuple[int, str]:
    """Roll for Investor talent. Returns (delta_unicreds, message)."""
    rank = char.talent_rank("INVESTOR")
    if rank == 0:
        return 0, ""
    from dice import d3
    roll = d3()
    if roll == 1:
        char.unicreds = max(0, char.unicreds - 100)
        return -100, f"Investor talent: bad day on the markets. -U100."
    gain = rank * 200
    char.unicreds += gain
    return gain, f"Investor talent: U{gain} from market gains."
