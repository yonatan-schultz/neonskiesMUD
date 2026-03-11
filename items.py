"""Item definitions and catalog for Neon Skies MUD."""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
import json, os


class ItemType(str, Enum):
    WEAPON    = "weapon"
    ARMOR     = "armor"
    BOOSTER   = "booster"
    CYPHER    = "cypher"
    BIOGRAFT  = "biograft"
    GEAR      = "gear"
    VEHICLE   = "vehicle"
    CODE_SLAB = "code_slab"
    HASH      = "hash"


class DamageType(str, Enum):
    BALLISTIC  = "ballistic"    # B
    LASER      = "laser"        # L
    PLASMA     = "plasma"       # P
    FUSION     = "fusion"       # F  (Immolative)
    MELEE      = "melee"        # M
    ENERGY     = "energy"       # E  (melee energy)
    NULL       = "null"         # N  (no damage type — ignores type matching)


@dataclass
class Item:
    id: str
    name: str
    item_type: ItemType
    wt: int = 0
    value: int = 0              # unicreds
    # weapon fields
    dmg: int = 0
    ap: int = 0                 # armor piercing
    damage_types: list[DamageType] = field(default_factory=list)
    hands: int = 1              # 1 or 2
    upkeep: int = 0
    # armor fields
    armor_val: int = 0
    armor_types: list[DamageType] = field(default_factory=list)  # damage types it reduces by 1 extra
    # booster fields
    booster_effect: str = ""    # description of effect, applied in code
    booster_dice_bonus: int = 0
    booster_pillar: str = ""    # Body/Mind/Soul/Cyber
    booster_saturation: int = 1
    # cypher fields
    cypher_effect: str = ""
    cypher_dice_bonus: int = 0  # bonus dice when loaded
    # biolograft fields
    biograft_effect: str = ""
    # vehicle fields
    cyber_score: int = 0        # for sync targeting
    frame: int = 0
    # general
    description: str = ""
    depleted: bool = False
    encrypted: bool = False
    encryption_level: int = 0
    quantity: int = 1           # for stackable items like boosters

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["item_type"] = self.item_type.value
        d["damage_types"] = [dt.value for dt in self.damage_types]
        d["armor_types"] = [dt.value for dt in self.armor_types]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Item":
        d = d.copy()
        d["item_type"] = ItemType(d["item_type"])
        d["damage_types"] = [DamageType(x) for x in d.get("damage_types", [])]
        d["armor_types"] = [DamageType(x) for x in d.get("armor_types", [])]
        return cls(**d)

    def short_desc(self) -> str:
        """One-line summary for inventory listing."""
        if self.item_type == ItemType.WEAPON:
            types = "/".join(dt.value[0].upper() for dt in self.damage_types)
            return f"{self.name} (WT{self.wt} DMG{self.dmg} AP{self.ap} [{types}])"
        if self.item_type == ItemType.ARMOR:
            return f"{self.name} (AR{self.armor_val} WT{self.wt} armor)"
        if self.item_type in (ItemType.BOOSTER, ItemType.CYPHER):
            return f"{self.name} x{self.quantity}"
        return self.name


# ---------------------------------------------------------------------------
# Catalog — static item templates loaded from items.json
# ---------------------------------------------------------------------------

_CATALOG: dict[str, Item] = {}


def load_catalog(path: str | None = None) -> None:
    global _CATALOG
    if path is None:
        path = os.path.join(os.path.dirname(__file__), "data", "items.json")
    with open(path) as f:
        data = json.load(f)
    _CATALOG = {d["id"]: Item.from_dict(d) for d in data}


def get(item_id: str) -> Optional[Item]:
    return _CATALOG.get(item_id)


def clone(item_id: str) -> Optional[Item]:
    """Return a fresh copy of a catalog item."""
    template = _CATALOG.get(item_id)
    if template is None:
        return None
    import copy
    return copy.deepcopy(template)


def all_items() -> list[Item]:
    return list(_CATALOG.values())


def by_type(t: ItemType) -> list[Item]:
    return [i for i in _CATALOG.values() if i.item_type == t]
