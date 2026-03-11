"""Character data model, creation, save/load, and stat helpers."""

from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict
from typing import TYPE_CHECKING, Optional
import items as items_mod
from items import Item, ItemType, DamageType

if TYPE_CHECKING:
    from server import PlayerSession


# ---------------------------------------------------------------------------
# Enums / constants
# ---------------------------------------------------------------------------

STRAINS = {
    "Eurasia":  {"tough": 1, "equip_wt_bonus": 1, "note": "+1 Tough, +1 EquipWT"},
    "DeepBlue": {"dev_pts": 3, "cyber": 1, "cyber_cap_bonus": 1, "note": "+3 DevPts, +1 Cyber (may exceed cap 5)"},
    "Delta-K":  {"equip_wt_bonus": 1, "knack": 1, "note": "+1 EquipWT, +1 Knack"},
    "Gen-31":   {"dev_pts": 3, "knack": 1, "note": "+3 DevPts, +1 Knack"},
    "Grumman":  {"dev_pts": 3, "tough": 1, "datastorm_immune": True, "note": "+3 DevPts, +1 Tough, Datastorm immune"},
    "Null":     {"no_neuralnet": True, "note": "No neuralnet — cannot dive/sync; immune to cyberburn & system shock"},
    "Skora":    {"soul": 1, "note": "+1 Soul"},
}

LIFESTYLES = {
    "Nomad":       {"upkeep": 0,   "storage_wt": 0,  "benefit": "Scavenge: adjust die roll by 1"},
    "Squalor":     {"upkeep": 80,  "storage_wt": 3,  "benefit": "+2D to avoid booster side-effects wearing off"},
    "Middle":      {"upkeep": 150, "storage_wt": 6,  "benefit": "Auto-cure 1 system shock each downtime"},
    "HighSociety": {"upkeep": 300, "storage_wt": 12, "benefit": "Party downtime auto-succeeds"},
}

TALENTS_DB: dict[str, str] = {
    "FIREARMS (IMMOLATIVE)":   "When attacking with Immolative firearm, +2D per Rank.",
    "CLOSE COMBAT (Melee)":    "+1D per Rank on melee contest.",
    "CLOSE COMBAT (Unarmed)":  "+1D per Rank on unarmed contest.",
    "TINKERER":                "Design/modify weapon or armor whose WT ≤ Ranks as downtime; expend 1 MSM, Sling [3×Mind].",
    "ATHLETIC":                "+Body score dice per Rank on athleticism Slings (not attacks).",
    "HAGGLER":                 "Sell for full price on Sling [Ranks×Soul]; fail = quarter price.",
    "STUNT DRIVER":            "As driver, change maneuver up to Ranks times between turns.",
    "JUNKIE":                  "+2D per Rank to avoid system shock when booster wears off.",
    "SCAVENGER":               "Adjust first D6 on Scavenge by ±1 per Rank.",
    "GRITTY":                  "Sling [Ranks] to ignore a wound once per wound received.",
    "ONE WITH THE MACHINE":    "+1 Biograft above Soul cap per Rank; +1 Cypher above Mind cap per Rank.",
    "CLEAN CODER":             "+1D per Rank when fending off OmniNet hazard with Cyber.",
    "NETSAGE":                 "Subtract up to D[Ranks] from hazard roll after OmniNet maneuver.",
    "PERCEPTIVE":              "+Mind score dice per Rank on perception/deduction Slings.",
    "DEXTROUS":                "+Mind score dice per Rank on precise manual tasks.",
    "IN THE ZONE":             "+2D on Code downtime Slings.",
    "CHEMIST":                 "Freeform: expend 1 MSM, Sling [3×Mind] to create Ranks doses of a booster.",
    "STUDIOUS":                "Select topic; +2D per Rank when knowledge of that topic applies.",
    "DUELIST":                 "+2D per Rank when checking armor piercing with melee.",
    "THERAPIST":               "Freeform: expend 1 MSM, Sling [3×Soul] to cure Ranks system shocks on a willing target.",
    "NATURAL SPARK":           "+3D per Rank on Awakening attempt roll; add original DevPts spent here to post-Awakening DevPts roll.",
    # Psionic Talents — Awakened characters only
    "EMPATHY":                 "Awakened: Sling[4+Soul] → know thoughts of Ranks people in Close Proximity.",
    "KINETICISM":              "Awakened: Sling[4+Mind] → deal Ranks direct damage to target.",
    "PRECOGNITION":            "Awakened: at downtime Sleep, Sling[4+Mind] → gain Ranks extra Deus Ex.",
    "SYMPATHETICISM":          "Awakened: Sling[4+Soul] → recover best of [Ranks]D6 wounds among chosen targets.",
    "TELEKINESIS":             "Awakened: Sling[4+Body] → move object up to ~30m (500/5000/50000kg limit by rank).",
    "TRANSLOCATION":           "Awakened: Sling[4+Body] → teleport self + Ranks others within Close Proximity.",
    "ROCKER":                  "Expend 1 MSM action: Sling [3×Soul]; success grants allies +Ranks+1 on next realspace Sling.",
    "SOCIALITE":               "+2D per Rank on Party downtime.",
    "FIELD MEDIC":             "Expend 1 MSM action: Sling [3×Soul]; success restores best of [Ranks]D6 wounds to target in Close Proximity.",
    "CHARISMATIC":             "+Soul score dice per Rank on social influence Slings.",
    "INSIGHTFUL":              "+Soul score dice per Rank on subtext/social reading Slings.",
    "INVESTOR":                "Each downtime: roll D3; 1=lose U100, else gain Ranks×200 unicreds.",
    "PASSIVE INCOME":          "Lifestyle Upkeep reduced by U50 per Rank.",
    "ACE HACK":                "+1D per Rank on Sync or Anchor actions.",
    "MARTIAL ARTIST":          "+2D per Rank on armor-piercing check with unarmed.",
    "STEALTHY":                "+Mind score dice per Rank on concealment/stealth Slings.",
}


# ---------------------------------------------------------------------------
# Dataclass
# ---------------------------------------------------------------------------

@dataclass
class Character:
    # Identity
    engram: str = ""
    strain: str = "Eurasia"
    description: str = ""
    alts: str = ""

    # Three pillars
    mind: int = 2
    soul: int = 2
    body: int = 2

    # Derived / resource pools
    cyber: int = 2
    knack: int = 3          # current Knack points (max = Knack score from sheet)
    knack_max: int = 3
    tough: int = 2          # Tough score (also = max wounds)
    wounds: int = 0
    burn: int = 0           # cyberburn (max = cyber score)
    system_shocks: list = field(default_factory=list)  # list of "Body"/"Mind"/"Soul"
    deus_ex: bool = True
    deus_ex_bonus: int = 0       # extra Deus Ex charges from PRECOGNITION
    booster_saturation: int = 0  # current (max 3)

    # Progression
    dev_pts: int = 20
    talents: dict = field(default_factory=dict)  # talent_name -> rank
    biografts: list = field(default_factory=list)
    cyphers: list = field(default_factory=list)  # installed cypher ids

    # Equipment
    equip_wt_bonus: int = 0
    inventory: list = field(default_factory=list)   # list of item dicts
    equipped_armor: dict | None = None
    equipped_weapons: list = field(default_factory=list)  # up to two item dicts

    # Economy
    unicreds: int = 400
    msm: int = 0
    lifestyle: str = "Squalor"

    # State
    location: str = "earthward_hub"
    omni_level: int | None = None     # None = realspace
    omni_seed: str | None = None
    is_subdued: bool = False
    awakened: bool = False
    awakening_pending: bool = False   # set when first entering subdued; cleared after attempt
    cybernecrosis: bool = False

    # Flags
    no_neuralnet: bool = False        # Null strain
    datastorm_immune: bool = False

    # Faction reputation — keyed by faction name, range -3 (hostile) to +3 (allied)
    faction_rep: dict = field(default_factory=dict)

    # Tutorial / progression
    tutorial_stage: int = 0           # 0 = not started; -1 = complete/skipped

    # ---------------------------------------------------------------------------
    # Computed properties
    # ---------------------------------------------------------------------------

    @property
    def equip_wt(self) -> int:
        return self.body + self.equip_wt_bonus

    @property
    def carry_wt(self) -> int:
        return 3

    @property
    def is_diving(self) -> bool:
        return self.omni_level is not None

    @property
    def effective_cyber(self) -> int:
        from grafts import cyber_bonus
        return max(0, self.cyber + cyber_bonus(self) - self.burn)

    MSM_CARRY_CAP: int = 5

    def add_msm(self, amount: int) -> int:
        """Add MSM up to the carry cap (5). Returns how much was actually added."""
        before = self.msm
        self.msm = min(self.MSM_CARRY_CAP, self.msm + amount)
        return self.msm - before

    def pillar_score(self, pillar: str) -> int:
        """Return effective score for a pillar, reduced by system shocks."""
        base = {"body": self.body, "mind": self.mind, "soul": self.soul}.get(pillar.lower(), 2)
        shock_count = self.system_shocks.count(pillar.capitalize())
        return max(0, base - shock_count)

    def sling_pool(self, pillar: str, talent_bonus: int = 0, knack_spent: int = 0) -> int:
        """Compute total dice for a Sling."""
        base = self.pillar_score(pillar)
        return base + talent_bonus + (knack_spent * 2)

    def talent_rank(self, name: str) -> int:
        return self.talents.get(name, 0)

    # Faction reputation helpers
    FACTIONS = ("blitzers", "corporate", "rcpd", "valkyries", "worker", "independent")
    REP_LABELS = {-3: "Hostile", -2: "Unfriendly", -1: "Cool",
                   0: "Neutral", 1: "Friendly", 2: "Trusted", 3: "Allied"}

    def get_rep(self, faction: str) -> int:
        return self.faction_rep.get(faction.lower(), 0)

    def change_rep(self, faction: str, delta: int) -> int:
        """Clamp rep to [-3, +3]. Returns new value."""
        faction = faction.lower()
        current = self.faction_rep.get(faction, 0)
        new = max(-3, min(3, current + delta))
        self.faction_rep[faction] = new
        return new

    # ---------------------------------------------------------------------------
    # Damage / healing
    # ---------------------------------------------------------------------------

    def take_wound(self, amount: int) -> int:
        """Apply wounds. Returns actual wounds taken."""
        if self.no_neuralnet:
            return 0
        was_subdued = self.is_subdued
        taken = min(amount, self.tough - self.wounds)
        self.wounds += taken
        if self.wounds >= self.tough:
            self.is_subdued = True
            # First time entering subdued — flag for Awakening attempt (if eligible)
            if not was_subdued and not self.awakened and not self.no_neuralnet:
                self.awakening_pending = True
        return taken

    def take_burn(self, amount: int) -> int:
        if self.no_neuralnet:
            return 0
        taken = min(amount, self.cyber - self.burn)
        self.burn += taken
        return taken

    def add_system_shock(self, shock_type: str | None = None) -> str:
        """Add a system shock (Body/Mind/Soul). Auto-picks if not given."""
        from dice import d3
        if shock_type is None:
            n = d3()
            shock_type = ["Body", "Mind", "Soul"][n - 1]
        # If that pillar is already at 0, re-roll for another
        for _ in range(3):
            if self.pillar_score(shock_type) > 0:
                break
            options = [p for p in ["Body", "Mind", "Soul"] if p != shock_type and self.pillar_score(p) > 0]
            if not options:
                break
            import random
            shock_type = random.choice(options)
        self.system_shocks.append(shock_type)
        return shock_type

    def remove_system_shock(self, shock_type: str | None = None) -> bool:
        if not self.system_shocks:
            return False
        if shock_type and shock_type in self.system_shocks:
            self.system_shocks.remove(shock_type)
            return True
        if shock_type is None:
            self.system_shocks.pop(0)
            return True
        return False

    def heal_wound(self, amount: int = 1) -> int:
        healed = min(amount, self.wounds)
        self.wounds -= healed
        if self.wounds < self.tough:
            self.is_subdued = False
        return healed

    def heal_burn(self, amount: int = 1) -> int:
        healed = min(amount, self.burn)
        self.burn -= healed
        return healed

    def consume_cypher(self, name: str) -> bool:
        """Remove one installed copy of a cypher (one-time use). Returns True if found."""
        name_lower = name.lower()
        for i, c in enumerate(self.cyphers):
            if c.lower() == name_lower:
                self.cyphers.pop(i)
                return True
        return False

    def full_heal(self) -> None:
        self.wounds = 0
        self.burn = 0
        self.system_shocks = []
        self.is_subdued = False
        self.deus_ex = True
        self.knack = self.knack_max

    # ---------------------------------------------------------------------------
    # Inventory helpers
    # ---------------------------------------------------------------------------

    def _inv_items(self) -> list[Item]:
        return [Item.from_dict(d) for d in self.inventory]

    def _equipped_wt(self) -> int:
        wt = 0
        if self.equipped_armor:
            wt += Item.from_dict(self.equipped_armor).wt
        for w in self.equipped_weapons:
            wt += Item.from_dict(w).wt
        return wt

    def can_equip(self, item: Item) -> bool:
        return self._equipped_wt() + item.wt <= self.equip_wt

    def add_item(self, item: Item) -> bool:
        self.inventory.append(item.to_dict())
        return True

    def remove_item(self, item_id: str) -> bool:
        for i, d in enumerate(self.inventory):
            if d["id"] == item_id:
                self.inventory.pop(i)
                return True
        return False

    def find_item(self, name: str) -> Optional[Item]:
        name_lower = name.lower()
        for d in self.inventory:
            if d["name"].lower().startswith(name_lower) or d["id"].lower() == name_lower:
                return Item.from_dict(d)
        return None

    # ---------------------------------------------------------------------------
    # Serialisation
    # ---------------------------------------------------------------------------

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Character":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    # ---------------------------------------------------------------------------
    # Display helpers
    # ---------------------------------------------------------------------------

    def sheet_lines(self) -> list[str]:
        from ansi import c, BOLD, BMAGENTA, BWHITE, BCYAN, BGREEN, BRED, BYELLOW, DIM, RESET
        lines = []
        lines.append(c(f"{'─'*50}", DIM))
        lines.append(c(f"  ENGRAM: {self.engram}  [{self.strain}]", BOLD, BMAGENTA))
        lines.append(c(f"  {self.alts or self.description}", DIM))
        lines.append(c(f"{'─'*50}", DIM))
        lines.append(
            f"  {c('MIND',BOLD)}:{c(str(self.pillar_score('mind')),BCYAN)}  "
            f"{c('SOUL',BOLD)}:{c(str(self.pillar_score('soul')),BCYAN)}  "
            f"{c('BODY',BOLD)}:{c(str(self.pillar_score('body')),BCYAN)}  "
            f"{c('CYBER',BOLD)}:{c(str(self.effective_cyber),BCYAN)}"
        )
        lines.append(
            f"  {c('KNACK',BOLD)}:{c(str(self.knack),BGREEN)}/{self.knack_max}  "
            f"{c('TOUGH',BOLD)}:{c(str(self.tough),BGREEN)}  "
            f"{c('WOUNDS',BOLD)}:{c(str(self.wounds),BRED)}/{self.tough}  "
            f"{c('BURN',BOLD)}:{c(str(self.burn),BRED)}/{self.cyber}"
        )
        shocks = ", ".join(self.system_shocks) if self.system_shocks else "none"
        lines.append(f"  {c('Sys.Shocks',BOLD)}: {c(shocks, BYELLOW)}  "
                     f"{c('DeusEx',BOLD)}: {c('Y' if self.deus_ex else 'N', BGREEN if self.deus_ex else BRED)}")
        lines.append(f"  {c('Unicreds',BOLD)}: {c('U'+str(self.unicreds), BGREEN)}  "
                     f"{c('MSM',BOLD)}: {c(str(self.msm), BYELLOW)}  "
                     f"{c('Lifestyle',BOLD)}: {self.lifestyle}")
        lines.append(f"  {c('Location',BOLD)}: {self.location}"
                     + (f"  {c('OmniNet Lvl',BOLD)}: {self.omni_level}" if self.is_diving else ""))
        # Equipment
        lines.append(c("  ── EQUIPPED ──", BOLD))
        armor_name = Item.from_dict(self.equipped_armor).name if self.equipped_armor else "None"
        lines.append(f"    Armor: {armor_name}")
        if self.equipped_weapons:
            for w in self.equipped_weapons:
                wi = Item.from_dict(w)
                lines.append(f"    Weapon: {wi.short_desc()}")
        else:
            lines.append("    Weapons: None")
        # Talents
        if self.talents:
            lines.append(c("  ── TALENTS ──", BOLD))
            for t, r in self.talents.items():
                lines.append(f"    {t} (Rank {r})")
        # Biografts
        bio_cap = self.soul + self.talents.get("ONE WITH THE MACHINE", 0)
        lines.append(c(f"  ── BIOGRAFTS ({len(self.biografts)}/{bio_cap}) ──", BOLD))
        if self.biografts:
            from items import get as _item_get
            for gid in self.biografts:
                proto = _item_get(gid)
                lines.append(f"    {proto.name if proto else gid}")
        else:
            lines.append("    (none installed)")
        # Cyphers
        cyp_cap = self.mind + self.talents.get("ONE WITH THE MACHINE", 0)
        lines.append(c(f"  ── CYPHERS ({len(self.cyphers)}/{cyp_cap}) ──", BOLD))
        if self.cyphers:
            from items import get as _item_get
            for cid in self.cyphers:
                proto = _item_get(cid)
                lines.append(f"    {proto.name if proto else cid}")
        else:
            lines.append("    (none installed)")
        lines.append(c(f"{'─'*50}", DIM))
        return lines
