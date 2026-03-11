"""Tutorial system — guided first-session experience."""

from __future__ import annotations
from typing import TYPE_CHECKING
from ansi import info, success as asuccess, warning, highlight

if TYPE_CHECKING:
    from character import Character
    from server import PlayerSession

# Tutorial stages (tutorial_stage value → description)
STAGES: list[dict] = [
    {
        "id": 1,
        "title": "Look Around",
        "hint": (
            "  [TUTORIAL 1/7] Welcome to Rook City. Type {LOOK} to examine your surroundings."
        ),
        "trigger": "look",
    },
    {
        "id": 2,
        "title": "Check Your Sheet",
        "hint": (
            "  [TUTORIAL 2/7] Good. Type {SHEET} to see your character stats, talents, and gear."
        ),
        "trigger": "sheet",
    },
    {
        "id": 3,
        "title": "Equip Your Weapon",
        "hint": (
            "  [TUTORIAL 3/7] Check your inventory with {INVENTORY}. "
            "Then {EQUIP <weapon name>} to ready it."
        ),
        "trigger": "equip",
    },
    {
        "id": 4,
        "title": "Move Around",
        "hint": (
            "  [TUTORIAL 4/7] Armed and ready. Use {GO <direction>} to move between rooms. "
            "Try GO NORTH, GO SOUTH, etc."
        ),
        "trigger": "go",
    },
    {
        "id": 5,
        "title": "Use a Booster",
        "hint": (
            "  [TUTORIAL 5/7] You start with 3 Kickstart boosters. "
            "Type {BOOST kickstart} to use one — boosters give a temporary edge in combat."
        ),
        "trigger": "boost",
    },
    {
        "id": 6,
        "title": "Dive the OmniNet",
        "hint": (
            "  [TUTORIAL 6/7] The OmniNet is cyberspace. Find an OmniNet terminal and type {STARTDIVE} "
            "to enter. Once inside, use {DIVE} to go deeper or {BAIL} to surface. "
            "EJECT is your emergency exit."
        ),
        "trigger": "startdive",
    },
    {
        "id": 7,
        "title": "Speak to a Contact",
        "hint": (
            "  [TUTORIAL 7/7] You're ready. Find an NPC and type {TALK <name>} to speak with them. "
            "Contacts offer jobs (type QUESTS to see active missions). "
            "Type {TUTORIAL SKIP} any time to dismiss these tips."
        ),
        "trigger": "talk",
    },
]

STAGE_BY_TRIGGER: dict[str, dict] = {s["trigger"]: s for s in STAGES}
COMPLETE = -1

# Aliases: map alternate command spellings to the canonical trigger
_MOVE_CMDS = {"n","s","e","w","u","d","north","south","east","west","up","down","ne","nw","se","sw"}
_TRIGGER_ALIASES: dict[str, str] = {
    "l": "look",
    **{c: "go" for c in _MOVE_CMDS},
}


def _fmt(text: str) -> str:
    """Replace {COMMAND} with highlighted command text."""
    import re
    return re.sub(r"\{([^}]+)\}", lambda m: highlight(m.group(1)), text)


def is_done(char: "Character") -> bool:
    return char.tutorial_stage == COMPLETE


def start(char: "Character") -> list[str]:
    """Auto-start tutorial on first login. Returns first hint lines."""
    if char.tutorial_stage != 0:
        return []
    char.tutorial_stage = 1
    return [
        info(""),
        info("  ─── TUTORIAL ─────────────────────────────────────────────────"),
        info("  Rook City doesn't hold your hand — but I'll make an exception."),
        info("  (Type TUTORIAL SKIP at any time to dismiss these tips.)"),
        info("  ──────────────────────────────────────────────────────────────"),
        info(""),
        info(_fmt(STAGES[0]["hint"])),
    ]


def on_command(char: "Character", cmd: str) -> list[str]:
    """Call this after every command dispatch. Returns hint lines to push, if any."""
    if is_done(char) or char.tutorial_stage == 0:
        return []

    current = char.tutorial_stage
    # Check if this command matches the current expected trigger
    stage_data = next((s for s in STAGES if s["id"] == current), None)
    if stage_data is None:
        return []

    normalized = _TRIGGER_ALIASES.get(cmd.lower(), cmd.lower())
    if normalized != stage_data["trigger"]:
        return []

    # Advance
    next_stage = current + 1
    if next_stage > len(STAGES):
        char.tutorial_stage = COMPLETE
        return [
            asuccess(""),
            asuccess("  [TUTORIAL COMPLETE] You know enough to survive. Good luck out there."),
            asuccess("  Type QUESTS to see available missions. Type JOURNAL for campaign progress."),
            asuccess(""),
        ]
    else:
        char.tutorial_stage = next_stage
        next_stage_data = STAGES[next_stage - 1]
        return [info(_fmt(next_stage_data["hint"]))]


def skip(char: "Character") -> list[str]:
    char.tutorial_stage = COMPLETE
    return [warning("  [TUTORIAL] Tips dismissed. Type TUTORIAL to review commands any time.")]


def show_commands() -> list[str]:
    """TUTORIAL command — show quick command reference."""
    lines = [
        info(""),
        info("  ─── QUICK REFERENCE ──────────────────────────────────────────"),
        info("  Navigation:  LOOK | GO <dir> | MAP"),
        info("  Character:   SHEET | INVENTORY | STATS | SPEND <talent>"),
        info("  Combat:      ATTACK <target> | EQUIP <item> | UNEQUIP <item>"),
        info("  Economy:     BUY | SELL | RECYCLE"),
        info("  Consumables: BOOST <booster>  (cyphers activate via SYNC in combat)"),
        info("  OmniNet:     STARTDIVE <seed> | DIVE | BAIL | RAID <obj> | DUEL <engram> | EJECT"),
        info("  Sync:        SYNC <device>"),
        info("  Chase:       CHASE <target> | MANEUVER <floor_it|swerve|brakes|bail>"),
        info("  Downtime:    SLEEP | CODE | SCAVENGE | HEAL | TRAIN | DAY JOB | PARTY"),
        info("  Psionic:     EMPATHY | KINETICISM <t> | SYMPATHETICISM | TELEKINESIS | TRANSLOCATION"),
        info("  MSM Talents: MEDIC [t] | CHEMIST | ROCKER | THERAPIST [t] | TINKERER <item>"),
        info("  Social:      TALK <npc> | HASH <engram> <msg>"),
        info("  Missions:    QUESTS | JOURNAL"),
        info("  ──────────────────────────────────────────────────────────────"),
        info(""),
    ]
    return lines
