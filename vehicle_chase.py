"""Vehicle chase system — rock-paper-scissors maneuver mechanic."""

from __future__ import annotations
import asyncio, random
from typing import TYPE_CHECKING, Optional

from dice import sling
from ansi import (
    success as asuccess, error as aerror, warning, info, dice_result
)

if TYPE_CHECKING:
    from server import PlayerSession

# Active chases keyed by engram of initiating player
ACTIVE_CHASES: dict[str, "VehicleChaseSession"] = {}

CHASE_MANEUVERS = ("floor_it", "swerve", "brakes", "bail")

# Rock-paper-scissors: key beats value
MANEUVER_BEATS = {
    "floor_it": "brakes",
    "swerve":   "floor_it",
    "brakes":   "swerve",
}

CHASE_HELP = """
  Vehicle Chase maneuvers:
    FLOOR IT  — beats Brakes; also counts toward escape (3 uses = escaped)
    SWERVE    — beats Floor It
    BRAKES    — beats Swerve
    BAIL      — disengage and end the chase

  Winner Slings[vehicle Frame]. Any 6 = 1 damage to loser's Frame.
  Chase ends when a vehicle reaches Frame 0, or you use FLOOR IT 3 times.
"""


class VehicleChaseSession:
    def __init__(
        self,
        session: "PlayerSession",
        target_engram: str,
        player_frame: int = 3,
        target_frame: int = 3,
    ) -> None:
        self.session = session
        self.engram = session.character.engram
        self.target_engram = target_engram
        self.player_frame: int = player_frame
        self.target_frame: int = target_frame
        self.floor_it_count: int = 0        # player's Floor It uses (3 = escape)
        self.round: int = 1
        self.active: bool = True
        self.pending_maneuver: Optional[asyncio.Event] = None
        self.chosen_maneuver: str = "floor_it"

    def push(self, msg: str) -> None:
        self.session.push(msg)

    def char(self):
        return self.session.character

    # -------------------------------------------------------------------------

    @property
    def is_bike(self) -> bool:
        """Bike rule: Frame ≤ 3 — driver AND passenger each act each round."""
        return self.player_frame <= 3

    async def run(self) -> None:
        self.push(info(f"\n  VEHICLE CHASE — target: {self.target_engram}"))
        self.push(info(f"  Your Frame: {self.player_frame} | Target Frame: {self.target_frame}"))
        if self.is_bike:
            self.push(info("  [BIKE RULE] Frame ≤ 3 — driver AND passenger both act each round."))
        self.push(info(CHASE_HELP))

        while self.active and self.player_frame > 0 and self.target_frame > 0 and self.floor_it_count < 3:
            bike_note = "  [BIKE] Passenger may also act." if self.is_bike else ""
            self.push(info(
                f"\n  --- Round {self.round} | Your Frame: {self.player_frame} "
                f"| Target Frame: {self.target_frame} "
                f"| Floor Its: {self.floor_it_count}/3 ---"
                + (f"\n{bike_note}" if bike_note else "")
            ))
            maneuver = await self._get_maneuver()

            if maneuver == "bail":
                self.push(warning("  You disengage from the chase."))
                break

            await self._resolve_round(maneuver)
            self.round += 1

        await self._end_chase()

    async def _get_maneuver(self) -> str:
        event = asyncio.Event()
        self.pending_maneuver = event
        self.chosen_maneuver = "floor_it"
        self.push(info("  Choose maneuver (floor_it / swerve / brakes / bail):"))
        try:
            await asyncio.wait_for(event.wait(), timeout=30.0)
        except asyncio.TimeoutError:
            self.push(warning("  (Timed out — defaulting to FLOOR IT.)"))
        self.pending_maneuver = None
        return self.chosen_maneuver

    def submit_maneuver(self, maneuver: str) -> bool:
        if maneuver not in CHASE_MANEUVERS:
            return False
        self.chosen_maneuver = maneuver
        if self.pending_maneuver:
            self.pending_maneuver.set()
        return True

    async def _resolve_round(self, maneuver: str) -> None:
        char = self.char()
        stunt_rank = char.talent_rank("STUNT DRIVER")

        if maneuver == "floor_it":
            self.floor_it_count += 1

        # NPC picks a random maneuver
        npc_move = random.choice(["floor_it", "swerve", "brakes"])
        self.push(f"  Your maneuver: {maneuver.upper()} | Target: {npc_move.upper()}")

        player_wins = MANEUVER_BEATS.get(maneuver) == npc_move
        npc_wins = MANEUVER_BEATS.get(npc_move) == maneuver

        if player_wins:
            frame_dice = self.player_frame + stunt_rank
            ok, rolls = sling(frame_dice)
            self.push(f"  You win the maneuver! Sling[{frame_dice}D]: {dice_result(rolls)}")
            if ok:
                self.target_frame = max(0, self.target_frame - 1)
                self.push(asuccess(f"  Hit! Target vehicle Frame: {self.target_frame}"))
            else:
                self.push(info("  Glancing blow — no damage."))
        elif npc_wins:
            ok, rolls = sling(self.target_frame)
            self.push(f"  Target wins the maneuver! Sling[{self.target_frame}D]: {dice_result(rolls)}")
            if ok:
                self.player_frame = max(0, self.player_frame - 1)
                self.push(aerror(f"  Your vehicle takes damage! Frame: {self.player_frame}"))
                # Collision damage: if vehicle disabled, driver takes 1 wound
                if self.player_frame <= 0:
                    char.take_wound(1)
                    self.push(aerror("  Crash! 1 wound from the impact."))
                    if char.awakening_pending:
                        from awakened import attempt_awakening
                        for msg in attempt_awakening(char):
                            self.push(msg)
            else:
                self.push(info("  They miss — no damage."))
        else:
            self.push(info("  Tie — neither gains advantage."))

        if self.target_frame <= 0 or self.player_frame <= 0:
            self.active = False

    async def _end_chase(self) -> None:
        self.active = False
        ACTIVE_CHASES.pop(self.engram, None)

        if self.target_frame <= 0:
            self.push(asuccess("  Target vehicle disabled — chase over."))
        elif self.player_frame <= 0:
            self.push(aerror("  Your vehicle is disabled — chase over."))
        elif self.floor_it_count >= 3:
            self.push(asuccess("  You floor it and escape! Chase over."))
        else:
            self.push(info("  Chase disengaged."))

        await self.session.save()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def start_chase(
    session: "PlayerSession",
    target_engram: str,
    player_frame: int = 3,
    target_frame: int = 3,
) -> Optional[VehicleChaseSession]:
    """Begin a vehicle chase for this player."""
    engram = session.character.engram
    if engram in ACTIVE_CHASES:
        return ACTIVE_CHASES[engram]
    chase = VehicleChaseSession(session, target_engram, player_frame, target_frame)
    ACTIVE_CHASES[engram] = chase
    asyncio.create_task(chase.run())
    return chase


def get_chase(engram: str) -> Optional[VehicleChaseSession]:
    return ACTIVE_CHASES.get(engram)
