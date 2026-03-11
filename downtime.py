"""Downtime system — end-of-night 3-action cycle."""

from __future__ import annotations
import asyncio
from typing import TYPE_CHECKING
from dice import sling, d6
from ansi import success as asuccess, error as aerror, info, warning

if TYPE_CHECKING:
    from character import Character
    from server import PlayerSession


DOWNTIME_OPTIONS = """
  Downtime actions — choose 3 (Sleep is mandatory):
    SLEEP    — recover all wounds, burn, shocks; restore Knack and Deus Ex
    CODE     — Sling[Mind]: compile new cyphers (success = Cyber-score cyphers installed)
    DAY JOB  — earn unicreds to cover lifestyle upkeep
    GARAGE   — restore vehicle frame, modify gun emplacements
    SCAVENGE — D6 scrounge for unicreds
    PARTY    — Sling[Soul]: social benefit, faction rep
    HEAL     — visit patcher (U100 per wound/burn)
    TRAIN    — spend DevPts on talent ranks
"""


async def run_downtime(session: "PlayerSession") -> list[str]:
    char = session.character
    session.push(info("\n  === DOWNTIME (3 actions — Sleep is mandatory) ==="))
    session.push(DOWNTIME_OPTIONS)

    results: list[str] = []
    sleep_taken = False

    for action_num in range(1, 4):
        if action_num == 3 and not sleep_taken:
            session.push(warning("  (Final action — Sleep is mandatory. Resting now...)"))
            choice = "sleep"
        else:
            session.in_downtime = True
            session.push(info(f"\n  Action {action_num}/3 — Choose action:"))

            event = asyncio.Event()
            session.downtime_event = event
            session.downtime_choice = ""

            try:
                await asyncio.wait_for(event.wait(), timeout=120.0)
            except asyncio.TimeoutError:
                session.downtime_choice = "sleep" if not sleep_taken else "scavenge"

            choice = session.downtime_choice.strip().lower()
            session.in_downtime = False
            session.downtime_event = None

        if choice == "sleep":
            sleep_taken = True

        result = await _handle_downtime(char, choice, session)
        results.extend(result)

    # Upkeep
    from economy import pay_upkeep, apply_investor
    paid, warn = pay_upkeep(char)
    results.append(f"  Upkeep paid: U{paid}.")
    results.extend(warn)
    gain, inv_msg = apply_investor(char)
    if inv_msg:
        results.append(f"  {inv_msg}")

    # Lifestyle benefit
    if char.lifestyle == "Middle" and char.system_shocks:
        char.remove_system_shock()
        results.append("  Middle-class benefit: 1 system shock cured.")

    await session.save()
    results.append(info("  Dawn approaches. Back to the grind."))
    return results


async def _handle_downtime(char: "Character", choice: str, session: "PlayerSession") -> list[str]:
    log = []

    if choice in ("sleep", "rest"):
        wounds_cleared = char.wounds
        burn_cleared = char.burn
        shocks_cleared = len(char.system_shocks)
        char.wounds = 0
        char.burn = 0
        char.system_shocks = []
        char.is_subdued = False
        char.deus_ex = True
        char.knack = char.knack_max
        char.booster_saturation = 0
        log.append(asuccess(
            f"  SLEEP: Full recovery — {wounds_cleared} wound(s) healed, "
            f"{burn_cleared} burn cleared, {shocks_cleared} shock(s) removed. "
            f"Knack and Deus Ex restored."
        ))
        # PRECOGNITION psionic: extra Deus Ex on sleep
        if char.awakened and char.talent_rank("PRECOGNITION") > 0:
            from psionics import use_precognition
            log.extend(use_precognition(char))

    elif choice == "code":
        rank = char.talent_rank("IN THE ZONE")
        bonus = 2 * rank
        pool = char.pillar_score("mind") + bonus
        ok, rolls = sling(pool)
        from ansi import dice_result
        log.append(f"  CODE: Sling [{pool}D] {dice_result(rolls)}")
        if ok:
            cap = char.pillar_score("mind") + char.talent_rank("ONE WITH THE MACHINE")
            slots_available = max(0, cap - len(char.cyphers))
            count = min(char.cyber, slots_available)
            if count == 0:
                log.append(warning("  Neuralnet at capacity — no new cyphers installed."))
            else:
                import random
                codeable = [
                    "rootkit", "powershell", "coldboot", "bitflip",
                    "mindlance", "biosflash", "endsub", "nodejump",
                ]
                created = []
                for _ in range(count):
                    cypher_id = random.choice(codeable)
                    char.cyphers.append(cypher_id)
                    created.append(cypher_id)
                log.append(asuccess(f"  Success! Compiled {len(created)} cypher(s): {', '.join(created)}"))
        else:
            log.append(aerror("  Failed. The code was garbage. Try again tomorrow."))

    elif choice in ("day_job", "day job"):
        from character import LIFESTYLES
        ls = LIFESTYLES.get(char.lifestyle, {})
        upkeep = ls.get("upkeep", 150)
        char.unicreds += upkeep
        log.append(asuccess(f"  DAY JOB: Earned U{upkeep} to cover lifestyle costs."))

    elif choice == "garage":
        log.append(asuccess("  GARAGE: Vehicle frame fully restored and serviced."))
        log.append(info("  (Gun emplacement modifications completed.)"))

    elif choice == "scavenge":
        rank = char.talent_rank("SCAVENGER")
        roll = d6()
        if rank > 0:
            adjusted = max(1, min(6, roll + rank))
            log.append(f"  SCAVENGE: Rolled {roll}, Scavenger adjusted to {adjusted}.")
            roll = adjusted
        else:
            log.append(f"  SCAVENGE: Rolled {roll}.")
        if char.lifestyle == "Nomad":
            adjusted = max(1, min(6, roll + 1))
            log.append(f"  Nomad: die roll adjusted {roll} → {adjusted}.")
            roll = adjusted
        gain_table = {1: 0, 2: 50, 3: 100, 4: 150, 5: 200, 6: 300}
        gain = gain_table.get(roll, 0)
        char.unicreds += gain
        log.append(asuccess(f"  Found U{gain}. Total: U{char.unicreds}."))

    elif choice == "party":
        rank = char.talent_rank("SOCIALITE")
        pool = char.pillar_score("soul") * 3 + rank * 2
        if char.lifestyle == "HighSociety":
            ok = True
            rolls = [6]
        else:
            ok, rolls = sling(pool)
        from ansi import dice_result
        log.append(f"  PARTY: Sling [{pool}D] {dice_result(rolls)}")
        if ok:
            log.append(asuccess("  Great night out. +1 reputation with a faction of your choice."))
            session.push(info("  Which faction? (blitzers/corporate/rcpd/valkyries/worker/independent)"))
            session.in_downtime = True
            event2 = asyncio.Event()
            session.downtime_event = event2
            session.downtime_choice = ""
            try:
                await asyncio.wait_for(event2.wait(), timeout=60.0)
            except asyncio.TimeoutError:
                pass
            session.in_downtime = False
            session.downtime_event = None
            faction = session.downtime_choice.strip().lower()
            if faction in char.FACTIONS:
                new_rep = char.change_rep(faction, 1)
                label = char.REP_LABELS.get(new_rep, "")
                log.append(asuccess(f"  [{faction.capitalize()} rep +1] → {label} ({new_rep:+d})"))
            else:
                log.append(info("  No faction selected — rep unchanged."))
        else:
            log.append(info("  Mediocre night. No social gains."))

    elif choice == "heal":
        if char.wounds == 0 and char.burn == 0:
            log.append(info("  Nothing to heal."))
        else:
            cost = (char.wounds + char.burn) * 100
            if char.unicreds >= cost:
                char.unicreds -= cost
                char.heal_wound(char.wounds)
                char.heal_burn(char.burn)
                log.append(asuccess(f"  Patcher fixes you up. -U{cost}. Fully healed."))
            else:
                affordable = char.unicreds // 100
                remaining = affordable
                for _ in range(min(remaining, char.wounds)):
                    char.unicreds -= 100
                    char.heal_wound(1)
                    remaining -= 1
                for _ in range(min(remaining, char.burn)):
                    char.unicreds -= 100
                    char.heal_burn(1)
                log.append(warning(f"  Partial treatment. U{char.unicreds} remaining."))

    elif choice == "train":
        log.append(info(f"  You have {char.dev_pts} DevPts."))
        log.append(info("  Use SPEND <talent_name> to increase a talent rank (1 DevPt per rank increase)."))
        log.append(info("  This is an ongoing action — spend during the session."))

    else:
        log.append(warning(f"  Unknown action '{choice}'. Defaulting to Sleep."))
        wounds_cleared = char.wounds
        char.wounds = 0
        char.burn = 0
        char.system_shocks = []
        char.is_subdued = False
        char.deus_ex = True
        char.knack = char.knack_max
        char.booster_saturation = 0
        log.append(asuccess(f"  SLEEP: {wounds_cleared} wound(s) cleared."))

    return log
