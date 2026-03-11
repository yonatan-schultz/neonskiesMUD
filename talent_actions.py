"""MSM-consuming talent action commands."""

from __future__ import annotations
from typing import TYPE_CHECKING
from dice import sling
from ansi import success as asuccess, error as aerror, info, warning
from ansi import dice_result

if TYPE_CHECKING:
    from character import Character


def _check_msm(char: "Character", cost: int = 1) -> tuple[bool, str]:
    if char.msm < cost:
        return False, f"  Not enough MSM (have {char.msm}, need {cost})."
    return True, ""


def use_field_medic(char: "Character", target: "Character") -> list[str]:
    """FIELD MEDIC: expend 1 MSM, Sling[3×Body] → heal Ranks wounds on target."""
    rank = char.talent_rank("FIELD MEDIC")
    if rank == 0:
        return [aerror("  You don't have the FIELD MEDIC talent.")]
    ok_msm, err = _check_msm(char)
    if not ok_msm:
        return [aerror(err)]
    char.msm -= 1
    pool = 3 * char.body
    ok, rolls = sling(pool)
    log = [f"  FIELD MEDIC: Sling [{pool}D] {dice_result(rolls)}"]
    if ok:
        healed = min(rank, target.wounds)
        target.heal_wound(healed)
        log.append(asuccess(f"  Success! Healed {healed} wound(s) on {target.engram}."))
    else:
        log.append(aerror("  Failed. MSM used, no effect."))
    return log


def use_chemist(char: "Character") -> list[str]:
    """CHEMIST: expend 1 MSM, Sling[3×Mind] → create Ranks booster doses."""
    rank = char.talent_rank("CHEMIST")
    if rank == 0:
        return [aerror("  You don't have the CHEMIST talent.")]
    ok_msm, err = _check_msm(char)
    if not ok_msm:
        return [aerror(err)]
    char.msm -= 1
    pool = 3 * char.pillar_score("mind")
    ok, rolls = sling(pool)
    log = [f"  CHEMIST: Sling [{pool}D] {dice_result(rolls)}"]
    if ok:
        from items import clone as clone_item
        created = 0
        for _ in range(rank):
            b = clone_item("kickstart")
            if b:
                char.add_item(b)
                created += 1
        log.append(asuccess(f"  Synthesised {created} dose(s) of Kickstart."))
    else:
        log.append(aerror("  Failed. MSM used, no effect."))
    return log


def use_rocker(char: "Character", sessions: dict) -> list[str]:
    """ROCKER: expend 1 MSM, Sling[3×Soul] → inspire allies in same room."""
    rank = char.talent_rank("ROCKER")
    if rank == 0:
        return [aerror("  You don't have the ROCKER talent.")]
    ok_msm, err = _check_msm(char)
    if not ok_msm:
        return [aerror(err)]
    char.msm -= 1
    pool = 3 * char.pillar_score("soul")
    ok, rolls = sling(pool)
    log = [f"  ROCKER: Sling [{pool}D] {dice_result(rolls)}"]
    if ok:
        allies = [
            s.character for s in sessions.values()
            if s.character.location == char.location
            and s.character.engram != char.engram
        ]
        for ally in allies:
            ally.rocker_bonus = getattr(ally, "rocker_bonus", 0) + rank
        names = [a.engram for a in allies] or ["(no one nearby)"]
        log.append(asuccess(
            f"  Performance successful! +{rank}D bonus to {', '.join(names)} until next roll."
        ))
    else:
        log.append(aerror("  Failed. MSM used, no effect."))
    return log


def use_therapist(char: "Character", target: "Character") -> list[str]:
    """THERAPIST: expend 1 MSM, Sling[3×Soul] → cure Ranks system shocks on target."""
    rank = char.talent_rank("THERAPIST")
    if rank == 0:
        return [aerror("  You don't have the THERAPIST talent.")]
    ok_msm, err = _check_msm(char)
    if not ok_msm:
        return [aerror(err)]
    char.msm -= 1
    pool = 3 * char.pillar_score("soul")
    ok, rolls = sling(pool)
    log = [f"  THERAPIST: Sling [{pool}D] {dice_result(rolls)}"]
    if ok:
        cured = min(rank, len(target.system_shocks))
        for _ in range(cured):
            target.remove_system_shock()
        log.append(asuccess(f"  Therapy session complete. Cured {cured} system shock(s) on {target.engram}."))
    else:
        log.append(aerror("  Failed. MSM used, no effect."))
    return log


def use_tinkerer(char: "Character", item_name: str) -> list[str]:
    """TINKERER: expend 1 MSM, Sling[3×Mind] → design/modify weapon or armor."""
    rank = char.talent_rank("TINKERER")
    if rank == 0:
        return [aerror("  You don't have the TINKERER talent.")]
    ok_msm, err = _check_msm(char)
    if not ok_msm:
        return [aerror(err)]
    if not item_name:
        return [info(f"  Usage: TINKERER <item name>  (item WT must be ≤ {rank})")]
    item = char.find_item(item_name)
    if item is None:
        return [aerror(f"  '{item_name}' not in your inventory.")]
    if item.wt > rank:
        return [aerror(f"  Item WT {item.wt} exceeds your TINKERER rank {rank}.")]
    char.msm -= 1
    pool = 3 * char.pillar_score("mind")
    ok, rolls = sling(pool)
    log = [f"  TINKERER: Sling [{pool}D] {dice_result(rolls)}"]
    if ok:
        log.append(asuccess(f"  Modified {item.name}. (Narrative: specify the modification.)"))
        log.append(info("  Inform the GM of intended modification for mechanical effect."))
    else:
        log.append(aerror("  Failed. MSM used, no effect."))
    return log
