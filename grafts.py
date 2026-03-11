"""Biograft mechanical effects — centralised helpers.

Call these from combat.py, syncs.py, omninet.py, server.py, downtime.py.
All functions take a Character and return ints, bools, or list[str] log lines.
"""

from __future__ import annotations
from typing import TYPE_CHECKING
from ansi import success as asuccess, info, warning

if TYPE_CHECKING:
    from character import Character


# ---------------------------------------------------------------------------
# Primitive
# ---------------------------------------------------------------------------

def has(char: "Character", graft_id: str) -> bool:
    return graft_id in char.biografts


# ---------------------------------------------------------------------------
# Passive stat bonuses (called from Character properties / pillar_score)
# ---------------------------------------------------------------------------

def cyber_bonus(char: "Character") -> int:
    """neural_amp: +1 effective Cyber."""
    return 1 if has(char, "neural_amp") else 0


def armor_bonus(char: "Character") -> int:
    """subdermal_plate: +1 effective armor value."""
    return 1 if has(char, "subdermal_plate") else 0


def melee_wound_reduction(char: "Character") -> int:
    """bone_lace: reduce melee wounds received by 1."""
    return 1 if has(char, "bone_lace") else 0


def ballistic_wound_reduction(char: "Character") -> int:
    """magnetoshield: reduce ballistic wounds received by 1."""
    return 1 if has(char, "magnetoshield") else 0


def mind_sling_bonus(char: "Character") -> int:
    """synapse_weave: +1D on Mind Slings for non-Cyber tasks."""
    return 1 if has(char, "synapse_weave") else 0


def sling_bonus_when_knackless(char: "Character") -> int:
    """adrenadendrites: +1D on all non-psionic Slings when knack = 0."""
    if has(char, "adrenadendrites") and char.knack == 0:
        return 1
    return 0


# ---------------------------------------------------------------------------
# Per-combat once-use effects (tracked via char.combat_grafts_used set)
# ---------------------------------------------------------------------------

def _has_combat_use(char: "Character", graft_id: str) -> bool:
    used = getattr(char, "combat_grafts_used", set())
    return has(char, graft_id) and graft_id not in used


def _mark_used(char: "Character", graft_id: str) -> None:
    if not hasattr(char, "combat_grafts_used"):
        char.combat_grafts_used = set()
    char.combat_grafts_used.add(graft_id)


def clear_combat_grafts(char: "Character") -> None:
    """Call at the end of every combat to reset per-combat use flags."""
    if hasattr(char, "combat_grafts_used"):
        char.combat_grafts_used.clear()


def first_attack_bonus(char: "Character") -> int:
    """adrenal_pump: +2D on first attack roll in any combat encounter."""
    if _has_combat_use(char, "adrenal_pump"):
        _mark_used(char, "adrenal_pump")
        return 2
    return 0


def check_mev_reflector(char: "Character", dmg_types: list) -> tuple[bool, list[str]]:
    """mev_reflector: once per combat, negate one energy/plasma wound entirely."""
    from items import DamageType
    energy_types = {DamageType.ENERGY, DamageType.PLASMA, DamageType.LASER}
    if set(dmg_types) & energy_types and _has_combat_use(char, "mev_reflector"):
        _mark_used(char, "mev_reflector")
        return True, [info("  mev_reflector activates — energy wound negated! (used for this combat)")]
    return False, []


def check_snapfire_reflex(char: "Character") -> tuple[bool, list[str]]:
    """snapfire_reflex: once per combat, free pistol attack when enemy enters Close Proximity."""
    if _has_combat_use(char, "snapfire_reflex"):
        _mark_used(char, "snapfire_reflex")
        return True, [info("  snapfire_reflex triggers — free pistol shot! (used for this combat)")]
    return False, []


# ---------------------------------------------------------------------------
# Damage modifier — called after hit confirmed, before take_wound
# ---------------------------------------------------------------------------

def apply_incoming_wound_mods(
    char: "Character",
    wounds: int,
    dmg_types: list,
) -> tuple[int, list[str]]:
    """Reduce incoming wounds based on equipped grafts. Returns (modified_wounds, log)."""
    from items import DamageType
    log = []

    # mev_reflector — once per combat negate energy wound entirely
    negated, negate_log = check_mev_reflector(char, dmg_types)
    if negated:
        log.extend(negate_log)
        return 0, log

    # bone_lace — melee reduction
    if DamageType.MELEE in dmg_types and has(char, "bone_lace"):
        red = melee_wound_reduction(char)
        wounds = max(0, wounds - red)
        if red:
            log.append(info(f"  bone_lace absorbs {red} melee wound(s)."))

    # magnetoshield — ballistic reduction
    if DamageType.BALLISTIC in dmg_types and has(char, "magnetoshield"):
        red = ballistic_wound_reduction(char)
        wounds = max(0, wounds - red)
        if red:
            log.append(info(f"  magnetoshield deflects {red} ballistic wound(s)."))

    return wounds, log


def apply_flak_burster(defender: "Character", attacker_take_wound_fn) -> list[str]:
    """flak_burster: attacker takes 1 wound when dealing melee wounds to this character."""
    if has(defender, "flak_burster"):
        attacker_take_wound_fn(1)
        return [warning("  flak_burster detonates — attacker takes 1 wound!")]
    return []


# ---------------------------------------------------------------------------
# OmniNet / dive effects
# ---------------------------------------------------------------------------

def check_pain_editor(char: "Character") -> bool:
    """pain_editor: ignore first system shock per dive. Returns True if shock absorbed."""
    used_key = "_pain_editor_used"
    if has(char, "pain_editor") and not getattr(char, used_key, False):
        setattr(char, used_key, True)
        return True
    return False


def reset_pain_editor(char: "Character") -> None:
    """Call at end of dive."""
    if hasattr(char, "_pain_editor_used"):
        char._pain_editor_used = False


def is_daemon_immune(char: "Character") -> bool:
    """cortexwrap: immune to Daemon eject consequence."""
    return has(char, "cortexwrap")


def check_obfuscater(char: "Character") -> tuple[bool, list[str]]:
    """obfuscater: once per dive, treat engram as anonymous to RCPD Dark Horse."""
    used_key = "_obfuscater_used"
    if has(char, "obfuscater") and not getattr(char, used_key, False):
        setattr(char, used_key, True)
        return True, [info("  obfuscater masks your engram — Dark Horse alarm suppressed! (once per dive)")]
    return False, []


def reset_obfuscater(char: "Character") -> None:
    """Call at end of dive."""
    if hasattr(char, "_obfuscater_used"):
        char._obfuscater_used = False


def on_dive_complete(char: "Character") -> list[str]:
    """deep_learning_module: +1 DevPt on successful dive completion."""
    if has(char, "deep_learning_module"):
        char.dev_pts += 1
        return [asuccess("  deep_learning_module: +1 DevPt from dive experience.")]
    return []


# ---------------------------------------------------------------------------
# Sync bonuses
# ---------------------------------------------------------------------------

def spike_bonus(char: "Character") -> int:
    """neuraldeck_warrior: +2D on Spike syncs."""
    return 2 if has(char, "neuraldeck_warrior") else 0


def reboot_bonus(char: "Character") -> int:
    """neuraldeck_saboteur: +2D on Reboot syncs."""
    return 2 if has(char, "neuraldeck_saboteur") else 0


def interface_bonus(char: "Character") -> int:
    """neuraldeck_engineer: +2D on Interface syncs."""
    return 2 if has(char, "neuraldeck_engineer") else 0


def fault_amp_burn(char: "Character") -> int:
    """fault_amp: +1 cyberburn dealt via any Sync."""
    return 1 if has(char, "fault_amp") else 0


# ---------------------------------------------------------------------------
# Server / item use effects
# ---------------------------------------------------------------------------

def on_booster_use(char: "Character") -> list[str]:
    """blood_buddy: heal 1 wound when receiving a booster."""
    if has(char, "blood_buddy") and char.wounds > 0:
        char.heal_wound(1)
        return [asuccess("  blood_buddy: healed 1 wound from booster use.")]
    return []


# ---------------------------------------------------------------------------
# Downtime / per-downtime once-use
# ---------------------------------------------------------------------------

def on_downtime_start(char: "Character") -> None:
    """Reset per-downtime once-use graft flags."""
    if hasattr(char, "_emp_flare_used"):
        char._emp_flare_used = False


def check_blast_pods(char: "Character", targets: list["Character"]) -> list[str]:
    """blast_pods: once per combat, deal 1 direct damage to all in Close Proximity. Requires subdued."""
    if not has(char, "blast_pods"):
        return [warning("  blast_pods not installed.")]
    if not char.is_subdued:
        return [warning("  blast_pods only trigger when subdued.")]
    if not _has_combat_use(char, "blast_pods"):
        return [warning("  blast_pods already used this combat.")]
    _mark_used(char, "blast_pods")
    log = [warning("  blast_pods: subdermal charges DETONATE!")]
    for t in targets:
        t.take_wound(1)
        log.append(warning(f"  {t.engram} takes 1 direct wound (wounds: {t.wounds}/{t.tough})."))
    return log


def check_emp_flare(char: "Character", targets: list["Character"]) -> list[str]:
    """emp_flare: once per downtime, deal 2 cyberburn to all Infused (non-Null) in Close Proximity."""
    used_key = "_emp_flare_used"
    if not has(char, "emp_flare") or getattr(char, used_key, False):
        return [warning("  emp_flare not available (not installed or already used this downtime).")]
    setattr(char, used_key, True)
    log = [info("  emp_flare: EMP burst detonates!")]
    for t in targets:
        if not t.no_neuralnet:
            t.take_burn(2)
            log.append(warning(f"  {t.engram} takes 2 cyberburn (burn: {t.burn}/{t.cyber})."))
    return log


# ---------------------------------------------------------------------------
# Sling pool helpers (for server command handlers)
# ---------------------------------------------------------------------------

def athletic_bonus(char: "Character") -> int:
    """explosive_knee_braces: +2D on Athletic Slings involving movement/jumping."""
    return 2 if has(char, "explosive_knee_braces") else 0


def firearm_range_bonus(char: "Character") -> int:
    """infinioptics: +2D on ranged firearm attacks (range penalties removed separately)."""
    return 2 if has(char, "infinioptics") else 0


def stealth_bonus(char: "Character") -> int:
    """enviromelder: +3D on stealth Slings."""
    return 3 if has(char, "enviromelder") else 0


def social_bonus(char: "Character") -> int:
    """vanity_mod: +1D on social Slings where appearance matters."""
    return 1 if has(char, "vanity_mod") else 0


def perception_bonus(char: "Character") -> int:
    """watchdog_servo: +2D on Perceptive Slings."""
    return 2 if has(char, "watchdog_servo") else 0


def disguise_bonus(char: "Character") -> int:
    """masque: +3D on disguise / impersonation Slings."""
    return 3 if has(char, "masque") else 0


def mad_module_attack_bonus(char: "Character") -> int:
    """mad_module: +2D to attacks while subdued."""
    return 2 if has(char, "mad_module") and char.is_subdued else 0
