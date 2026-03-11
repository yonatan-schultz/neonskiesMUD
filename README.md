# Neon Skies MUD

A telnet MUD set in Rook City, 2150. Built on the *Neon Skies Core v1.7* ruleset by William Buchanan (Wyloch's Armory LLC). Python asyncio server, port 4000.

---

## Quick Start

### Prerequisites
- Python 3.12+
- `telnet` or any MUD client (e.g. [MUSHclient](https://www.mushclient.com/), [Mudlet](https://www.mudlet.org/), [TinTin++](https://tintin.mudhalla.net/))
- `ANTHROPIC_API_KEY` (optional — enables LLM-powered NPC dialogue; NPCs fall back to scripted responses without it)

### Launch the server

```bash
chmod +x start.sh
./start.sh
```

The script creates a `.venv`, installs dependencies (`aiosqlite`, `anthropic`), and starts the server.

Or manually:

```bash
python3 -m venv .venv
.venv/bin/pip install aiosqlite anthropic
.venv/bin/python server.py
```

### Connect

```bash
telnet localhost 4000
```

The server listens on `0.0.0.0:4000` by default. To change the port, edit `config.py`.

---

## Player Commands

### Navigation
| Command | Description |
|---------|-------------|
| `LOOK` | Describe the current room |
| `GO <direction>` | Move (north, south, east, west, up, down) |
| `MAP` | Show nearby room connections |

### Character
| Command | Description |
|---------|-------------|
| `SHEET` | Display your full character sheet |
| `INVENTORY` / `INV` | Show carried items |
| `STATS` | Quick stat summary |
| `SPEND <talent>` | Spend 1 DevPt to increase a talent rank |

### Combat
| Command | Description |
|---------|-------------|
| `ATTACK <target>` | Initiate or join combat |
| `MANEUVER <action>` | Combat maneuver (melee/ranged action) |
| `EQUIP <item>` | Equip weapon or armor |
| `UNEQUIP <item>` | Unequip item |

### Economy
| Command | Description |
|---------|-------------|
| `BUY <item>` | Purchase from a vendor in the room |
| `SELL <item>` | Sell an item to a vendor (HAGGLER talent applies) |
| `RECYCLE <item>` | Convert item to MSM (costs U10; WT → MSM units; carry cap 5) |
| `TRANSFER <engram> <amount>` | Send unicreds to another player |

### Consumables
| Command | Description |
|---------|-------------|
| `BOOST <booster>` | Use a booster (max 3 active; saturation applies) |
| `USE <cypher>` | Activate a cypher (one-time use; consumed on trigger) |

### OmniNet (Diving)
| Command | Description |
|---------|-------------|
| `DIVE` | Enter the OmniNet |
| `EJECT` | Emergency exit from OmniNet |
| `DEEP` / `BAIL` | Dive deeper / ascend one level |
| `RAID <objective>` | Attempt to hack an objective |
| `DUEL <engram>` | Attack another diver |
| `ANCHOR` | (Realspace) Bolster a diving ally (+1D on next fend-off) |

### Syncing (Device hacking)
| Command | Description |
|---------|-------------|
| `SYNC <device>` | Attempt to interface-sync a device in the room |

### Vehicle Chase
| Command | Description |
|---------|-------------|
| `CHASE <target>` | Initiate a vehicle chase |
| `MANEUVER floor_it` | Floor It — beats Brakes; 3 uses = escape |
| `MANEUVER swerve` | Swerve — beats Floor It |
| `MANEUVER brakes` | Brakes — beats Swerve |
| `MANEUVER bail` | Disengage and end the chase |

### Downtime (3 actions per night; Sleep is mandatory)
| Action | Effect |
|--------|--------|
| `SLEEP` | Full recovery (wounds, burn, shocks, Knack, Deus Ex) |
| `CODE` | Sling[Mind] → compile cyphers (success = Cyber count installed) |
| `DAY JOB` | Earn unicreds equal to lifestyle upkeep |
| `SCAVENGE` | D6 roll for unicreds (SCAVENGER talent adjusts) |
| `PARTY` | Sling[Soul×3] → faction rep gain |
| `HEAL` | Pay U100/wound+burn at a patcher |
| `TRAIN` | Spend DevPts on talent ranks |
| `GARAGE` | Restore vehicle frame |

### Psionic Talents (Awakened characters only)
| Command | Description |
|---------|-------------|
| `EMPATHY` | Read thoughts of Ranks people in Close Proximity |
| `KINETICISM <target>` | Deal Ranks direct damage to a target |
| `SYMPATHETICISM [target]` | Recover [Ranks]D6 wounds on chosen targets |
| `TELEKINESIS <object>` | Move object up to ~30m |
| `TRANSLOCATION [targets]` | Teleport self + Ranks others |

### MSM Talent Actions (consumes 1 MSM each)
| Command | Description |
|---------|-------------|
| `MEDIC [target]` | Sling[3×Body] → heal Ranks wounds on target |
| `CHEMIST` | Sling[3×Mind] → synthesise Ranks booster doses |
| `ROCKER` | Sling[3×Soul] → allies in room gain +Ranks bonus until next roll |
| `THERAPIST [target]` | Sling[3×Soul] → cure Ranks system shocks on target |
| `TINKERER <item>` | Sling[3×Mind] → modify weapon/armor (WT ≤ Ranks) |

---

## Running Tests

```bash
.venv/bin/python -m pytest tests/ -q
```

265 tests across 11 modules. Requires `pytest` and `pytest-asyncio`:

```bash
.venv/bin/pip install pytest pytest-asyncio
```

---

## Configuration

`config.py`:
```python
HOST = "0.0.0.0"   # bind address
PORT = 4000         # telnet port
DB_PATH = "neonskies.db"  # SQLite database
```

Set `ANTHROPIC_API_KEY` in your environment for LLM NPC dialogue.

---

## Project Structure

```
server.py          — main server, player session, command dispatch
character.py       — Character dataclass, STRAINS, TALENTS_DB
combat.py          — CombatSession, round resolution
omninet.py         — OmniNet dive system, hazard table
syncs.py           — device sync / interface hacking
vehicle_chase.py   — RPS maneuver chase system
downtime.py        — 3-action downtime cycle
awakened.py        — Awakening mechanic (post-subdued psionic trigger)
psionics.py        — 6 psionic talent commands
talent_actions.py  — MSM-consuming talent commands
economy.py         — transactions, upkeep, HAGGLER, sell values
items.py           — Item catalog loader
npc.py             — NPC class, AI dialogue, faction/patrol logic
world.py           — Room/World loader
quests.py          — Quest + objective system
db.py              — aiosqlite persistence
llm.py             — Anthropic API wrapper for NPC dialogue
data/              — JSON: items, rooms, NPCs, quests, world data
tests/             — pytest test suite
```
