"""OmniNet dive state machine."""

from __future__ import annotations
import asyncio, random
from typing import TYPE_CHECKING, Optional
from dice import hazard_roll, sling, contest, d3
from ansi import omni, error as aerror, success as asuccess, warning, dice_result, info

if TYPE_CHECKING:
    from character import Character
    from server import PlayerSession

# Active dive sessions keyed by engram
ACTIVE_DIVES: dict[str, "DiveSession"] = {}

# LEVEL NAMES
LEVEL_NAMES = {
    0: "realspace",
    1: "underNet",
    2: "secNet",
    3: "darkNet",
    4: "subNet",
    5: "milNet",
}

LEVEL_DESCS = {
    0: "You hover at realspace level — safe, encrypted, the world around you still visible.",
    1: "The underNet crystallises around you. Neon fractal structures pulse. Bulletin boards shimmer in the distance.",
    2: "The secNet. Social feeds cascade past you in waterfalls of light. Media. Email. Identity.",
    3: "The darkNet. The architecture becomes alien here. Everyone is anonymous. Commerce of questionable legality flows freely.",
    4: "The subNet. Corporate server-clusters loom like obsidian monoliths. Everything is guarded. Everything is valuable.",
    5: "The milNet. Silence. Absolute digital silence. The architecture here is military-grade geometric perfection. You feel watched.",
}

# Hazard table (D6 + level) -> (name, consequence)
HAZARD_TABLE = [
    (2,  "Antivirus", "lose_deus_ex"),
    (3,  "Diode",     "lose_all_knack"),
    (4,  "Loop",      "boosters_wear_off"),
    (5,  "Firewall",  "system_shock"),
    (6,  "ICE",       "direct_damage"),
    (7,  "Daemon",    "eject"),
]


def _lookup_hazard(roll: int) -> tuple[str, str]:
    for threshold, name, consequence in reversed(HAZARD_TABLE):
        if roll >= threshold:
            return name, consequence
    return "Antivirus", "lose_deus_ex"


class DiveSession:
    def __init__(self, session: "PlayerSession") -> None:
        self.session = session
        self.engram = session.character.engram
        self.level = 0
        self.seed: Optional[str] = None
        self.dark_horse_level: Optional[int] = None  # None = not chasing
        self.prayer_circle_anchors: int = 0          # anchors available this turn
        self.active = True
        self.pending_action: Optional[asyncio.Event] = None
        self.pending_maneuver: Optional[str] = None

    def push(self, msg: str) -> None:
        self.session.push(msg)

    def char(self) -> "Character":
        return self.session.character

    # ---------------------------------------------------------------------------
    # Maneuvers
    # ---------------------------------------------------------------------------

    async def maneuver_dive(self) -> None:
        """Descend one level."""
        if self.level >= 5:
            self.push(aerror("  You are at milNet — cannot dive deeper."))
            return
        self.level += 1
        self.push(omni(f"  Diving to Level {self.level}: {LEVEL_NAMES[self.level]}"))
        self.push(info(f"  {LEVEL_DESCS[self.level]}"))
        await self._check_hazard()

    async def maneuver_bail(self) -> None:
        """Rise one level."""
        if self.level <= 0:
            await self._end_dive(success=True)
            return
        self.level -= 1
        self.push(omni(f"  Bailing to Level {self.level}: {LEVEL_NAMES[self.level]}"))
        if self.level == 0:
            await self._end_dive(success=True)
        else:
            await self._check_hazard()

    async def maneuver_raid(self, objective: str = "") -> None:
        """Perform the objective at current level."""
        self.push(omni(f"  RAID at Level {self.level} — {objective or 'executing objective...'}"))
        ok = await self._check_hazard()
        # coldBoot: clear 1 cyberburn only on a successful Raid hazard fend
        char = self.char()
        if ok and "coldboot" in char.cyphers and char.burn > 0:
            char.consume_cypher("coldboot")
            healed = char.heal_burn(1)
            if healed:
                self.push(asuccess("  coldBoot activated — 1 cyberburn cleared."))

    async def maneuver_duel(self, target_engram: str) -> None:
        """Attack another diver."""
        target = ACTIVE_DIVES.get(target_engram)
        if target is None or target.level != self.level:
            self.push(aerror(f"  '{target_engram}' is not diving on this level."))
            return
        self.push(omni(f"  DUEL vs {target_engram}!"))
        a_dice = self.char().effective_cyber
        if "battlemacro" in self.char().cyphers:
            a_dice += 2
            self.char().consume_cypher("battlemacro")
            self.push(info("  battleMacro active — +2D on Duel. (consumed)"))
        b_dice = target.char().effective_cyber
        if "battlemacro" in target.char().cyphers:
            b_dice += 2
            target.char().consume_cypher("battlemacro")
        winner, a_r, b_r = contest(a_dice, b_dice)
        self.push(f"  {dice_result(a_r)} vs {dice_result(b_r)}")
        if winner == "a":
            target.char().take_wound(1)
            target.session.push(f"  {aerror('Duel lost!')} 1 direct damage from {self.engram}. Your next turn is skipped.")
            self.push(f"  {asuccess('Duel won!')} {target_engram} takes 1 direct damage.")
        else:
            self.char().take_wound(1)
            self.push(f"  {aerror('Duel lost!')} 1 direct damage. Next turn skipped.")

    async def maneuver_eject(self) -> None:
        """Emergency disconnect."""
        self.push(warning(f"  EJECTING from Level {self.level}..."))
        await self._eject(voluntary=True)

    # ---------------------------------------------------------------------------
    # Hazard resolution
    # ---------------------------------------------------------------------------

    async def _check_hazard(self) -> bool:
        from world import WORLD
        char = self.char()
        room = WORLD.get_room(self.session.character.location)
        scrambler = room and room.scrambler

        roll = hazard_roll(self.level)
        hazard_name, consequence = _lookup_hazard(roll)

        # Netsage talent: subtract up to D[Ranks] from roll
        netsage_rank = char.talent_rank("NETSAGE")
        if netsage_rank > 0:
            from dice import d6
            reduction = d6() % netsage_rank + 1
            roll_display = f"{roll} - {reduction}(Netsage) = {max(2, roll - reduction)}"
            roll = max(2, roll - reduction)
            hazard_name, consequence = _lookup_hazard(roll)
        else:
            roll_display = str(roll)

        # Scrambler: re-roll once if in cybercafe
        if scrambler:
            roll2 = hazard_roll(self.level)
            h2, c2 = _lookup_hazard(roll2)
            self.push(info(f"  Scrambler active — hazard re-roll: {roll2} ({h2})"))
            roll, hazard_name, consequence = roll2, h2, c2

        self.push(omni(f"  Hazard roll: {roll_display} → {warning(hazard_name)}"))

        # powerShell cypher: reduce hazard roll by up to 3 (one-use)
        if "powershell" in char.cyphers:
            char.consume_cypher("powershell")
            roll = max(2, roll - 3)
            hazard_name, consequence = _lookup_hazard(roll)
            self.push(info("  powerShell activated — hazard roll -3."))

        # Fend off: Sling [Cyber - level]
        cc_rank = char.talent_rank("CLEAN CODER")
        fend_dice = max(0, char.effective_cyber - self.level + cc_rank)
        anchor_bonus = self.prayer_circle_anchors
        self.prayer_circle_anchors = 0

        # Hazard-specific cypher bonuses (one-use)
        cypher_bonus = 0
        if hazard_name in ("Diode", "ICE") and "nodejump" in char.cyphers:
            char.consume_cypher("nodejump")
            cypher_bonus += 3
            self.push(info("  nodeJump activated — +3D on fend-off."))
        elif hazard_name in ("Loop", "Firewall") and "endsub" in char.cyphers:
            char.consume_cypher("endsub")
            cypher_bonus += 3
            self.push(info("  endSub activated — +3D on fend-off."))
        elif hazard_name in ("Antivirus", "Daemon") and "rootkit" in char.cyphers:
            char.consume_cypher("rootkit")
            cypher_bonus += 3
            self.push(info("  rootKit activated — +3D on fend-off."))

        fend_total = fend_dice + anchor_bonus + cypher_bonus

        ok, rolls = sling(fend_total)
        self.push(f"  Fend off ({fend_total}D): {dice_result(rolls)}")

        if ok:
            self.push(asuccess("  Hazard neutralised."))
        else:
            await self._botch(hazard_name, consequence)
        return ok

    async def _botch(self, hazard_name: str, consequence: str) -> None:
        char = self.char()
        self.push(aerror(f"  BOTCH! {hazard_name} overwhelms your defences."))

        # Gain burn equal to current level
        burn_taken = char.take_burn(self.level)
        self.push(f"  +{burn_taken} cyberburn (total {char.burn}/{char.cyber}).")

        # Apply consequence
        if consequence == "lose_deus_ex":
            char.deus_ex = False
            self.push("  Deus Ex point lost.")
        elif consequence == "lose_all_knack":
            char.knack = 0
            self.push("  All Knack lost.")
        elif consequence == "boosters_wear_off":
            char.booster_saturation = 0
            self.push("  All active boosters wear off instantly.")
        elif consequence == "system_shock":
            from grafts import check_pain_editor
            if check_pain_editor(char):
                self.push(info("  pain_editor absorbs the system shock — ignored! (once per dive)"))
            else:
                st = char.add_system_shock()
                self.push(f"  System shock: {st} score reduced by 1.")
        elif consequence == "direct_damage":
            dmg = self.level
            char.take_wound(dmg)
            self.push(f"  {dmg} direct damage wounds received.")
            if char.awakening_pending:
                from awakened import attempt_awakening
                for msg in attempt_awakening(char):
                    self.push(msg)
            elif char.is_subdued:
                self.push(aerror("  You are SUBDUED. You must Eject or die on OmniNet."))
        elif consequence == "eject":
            from grafts import is_daemon_immune
            if is_daemon_immune(char):
                self.push(info("  cortexwrap: Daemon consequence absorbed — ejection prevented!"))
            else:
                self.push(warning("  Daemon forces immediate ejection!"))
                await self._eject(voluntary=False)
                return

        # RCPD alarm check
        from dice import d6
        if d6() == 1:
            from grafts import check_obfuscater
            suppressed, ob_log = check_obfuscater(char)
            if suppressed:
                for l in ob_log:
                    self.push(l)
            else:
                self.push(warning("  RCPD alarm triggered! A Dark Horse has been deployed."))
                self.dark_horse_level = max(1, self.level - 1)
                self.session.push(info(f"  Dark Horse is at Level {self.dark_horse_level}, closing in."))

        if char.is_subdued and not char.awakened:
            self.push(aerror("  CRITICAL: You are subdued on the OmniNet. Eject immediately."))

    async def _eject(self, voluntary: bool = False) -> None:
        char = self.char()
        from grafts import reset_pain_editor, reset_obfuscater
        reset_pain_editor(char)
        reset_obfuscater(char)
        if not voluntary:
            char.burn = char.cyber
            for _ in range(self.level):
                char.add_system_shock()
            self.push(aerror(f"  Full cyberburn ({char.cyber}) and {self.level} system shock(s)."))
        char.omni_level = None
        self.active = False
        ACTIVE_DIVES.pop(self.engram, None)
        self.push(warning("  You slam back into realspace. The world rushes in."))
        await self.session.save()

    async def _end_dive(self, success: bool = True) -> None:
        char = self.char()
        from grafts import on_dive_complete, reset_pain_editor, reset_obfuscater
        reset_pain_editor(char)
        reset_obfuscater(char)
        if success:
            for msg in on_dive_complete(char):
                self.push(msg)
        char.omni_level = None
        self.active = False
        ACTIVE_DIVES.pop(self.engram, None)
        if success:
            self.push(asuccess("  You surface back to realspace."))
        await self.session.save()

    # ---------------------------------------------------------------------------
    # Prayer circle support
    # ---------------------------------------------------------------------------

    def receive_anchor(self, bonus: int) -> None:
        """Called when a prayer circle member successfully Anchors."""
        self.prayer_circle_anchors += bonus
        self.push(info(f"  Anchor received (+{bonus}D on next hazard fend-off)."))

    # ---------------------------------------------------------------------------
    # Dark Horse tick (called from world tick)
    # ---------------------------------------------------------------------------

    async def dark_horse_tick(self) -> None:
        if self.dark_horse_level is None:
            return
        if self.dark_horse_level >= self.level:
            # Attack!
            self.push(warning(f"\n  Dark Horse attacks from Level {self.dark_horse_level}!"))
            char = self.char()
            a_dice = 3  # Dark Horse has Cyber 3 (from rulebook p.196 proxy)
            b_dice = char.effective_cyber
            winner, a_r, b_r = contest(a_dice, b_dice)
            self.push(f"  {dice_result(a_r)} vs {dice_result(b_r)}")
            if winner == "b":
                self.push(asuccess("  You repel the Dark Horse!"))
            else:
                char.take_wound(1)
                if char.omni_level is not None:
                    char.knack = 0
                self.push(aerror("  Dark Horse hits! 1 direct wound, all Knack lost."))
        else:
            # Advance
            self.dark_horse_level += 1
            self.push(warning(f"  Dark Horse advances to Level {self.dark_horse_level}."))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def start_dive(session: "PlayerSession", seed: str) -> Optional[DiveSession]:
    char = session.character
    if char.no_neuralnet:
        return None
    if char.engram in ACTIVE_DIVES:
        return ACTIVE_DIVES[char.engram]
    ds = DiveSession(session)
    ds.seed = seed
    char.omni_level = 0
    ACTIVE_DIVES[char.engram] = ds
    session.push(omni(f"\n  Initiating OmniNet dive with seed: '{seed}'"))
    session.push(info(f"  {LEVEL_DESCS[0]}"))
    session.push(info("  Commands: DIVE | BAIL | RAID <objective> | DUEL <engram> | EJECT"))
    await session.save()
    return ds


def get_dive(engram: str) -> Optional[DiveSession]:
    return ACTIVE_DIVES.get(engram)


async def purge_action(supporter_session: "PlayerSession", diver_engram: str) -> list[str]:
    """Prayer circle: Purge action — attempt to clear RCPD Dark Horse track."""
    log = []
    char = supporter_session.character
    if char.no_neuralnet:
        return ["  Nulls cannot Purge — no neuralnet."]
    dive = ACTIVE_DIVES.get(diver_engram)
    if dive is None:
        return [f"  {diver_engram} is not diving."]
    if dive.dark_horse_level is None:
        return [f"  {diver_engram} has no Dark Horse in pursuit."]
    # Purge: Sling[Cyber + ACE HACK rank]. Success clears the Dark Horse.
    a_dice = char.effective_cyber + char.talent_rank("ACE HACK")
    ok, rolls = sling(a_dice)
    log.append(f"  Purge attempt for {diver_engram} ({a_dice}D): {dice_result(rolls)}")
    if ok:
        dive.dark_horse_level = None
        log.append(asuccess("  Dark Horse signature wiped. RCPD track cleared."))
        dive.push(info(f"  [{char.engram}] has purged the Dark Horse — you're clean."))
    else:
        log.append(info("  Purge failed — Dark Horse still closing in."))
    return log


async def anchor_action(supporter_session: "PlayerSession", diver_engram: str) -> list[str]:
    """Prayer circle: Anchor action."""
    log = []
    char = supporter_session.character
    if char.no_neuralnet:
        return ["  Nulls cannot Anchor — no neuralnet."]
    dive = ACTIVE_DIVES.get(diver_engram)
    if dive is None:
        return [f"  {diver_engram} is not diving."]
    a_dice = char.effective_cyber + char.talent_rank("ACE HACK")
    ok, rolls = sling(a_dice)
    log.append(f"  Anchor attempt for {diver_engram}: {dice_result(rolls)}")
    if ok:
        dive.receive_anchor(1)
        log.append(asuccess("  Anchor delivered — diver gets +1D on next hazard fend."))
        # Recover knack on 3+ sixes
        sixes = sum(1 for r in rolls if r == 6)
        if sixes >= 3 and char.knack < char.knack_max:
            char.knack += 1
            log.append(info("  Knack point recovered from the feedback!"))
    else:
        log.append(info("  Anchor failed — routines dissolved."))
    return log
