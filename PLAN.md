# NEON SKIES MUD — Development Plan

**Setting:** Rook City, 2150. Half cyberpunk, half mad science.
**Ruleset:** Neon Skies Core v1.7 by William Buchanan (Wyloch's Armory LLC)

> **Status snapshot (last updated: 2026-03-06)**
> Phases 1–11 complete. 265 tests passing. Ready for playtesting.
>
> **Phase 11 additions:**
> - Tutorial: 7-stage guided flow (TUTORIAL / TUTORIAL SKIP)
> - Campaigns: "Dawnbreaker Protocol" (4 acts), "Blitzer Rising" (2 acts), "Valkyrie Protocols" (3 acts)
> - JOURNAL command shows campaign progress; prereq/unlock chains enforced
> - Biograft mechanical integration: grafts.py centralises all effects (combat, syncs, omninet, downtime, boosters)
> - Faction reputation: tracked (-3 to +3), applied from quest rewards; REPUTATION command; NPC vendor refusals at -2; dialogue blocked at -3; PARTY downtime applies rep
> - Party system: PARTY CREATE/INVITE/ACCEPT/LEAVE/LIST (runtime, SESSION_MAP)
> - SLING <pillar> [description]: freeform sling with keyword-based graft bonus detection
> - EMPFLARE / BLASTPODS: manual biograft trigger commands
> - All quests have faction_rewards; PASSIVE INCOME talent now actually applied in pay_upkeep
> - HELP text updated; all ACTIVE_SESSIONS refs replaced with SESSION_MAP

---

## 1. Architecture Overview

### Technology Stack
- **Runtime:** Python 3.12+ with `asyncio`
- **Protocol:** Telnet (standard MUD) via `asyncio` streams; optional ANSI color support
- **Persistence:** SQLite via `aiosqlite` for async-safe DB access
- **NPC AI:** Claude API (`claude-sonnet-4-6`) for conversational NPCs and quest givers
- **Structure:** Single-process, event-loop driven; rooms, characters, and NPCs all live in shared async state

### Concurrency Model
- Each player connection is an `asyncio` task with its own reader/writer pair
- All game state (rooms, combat rounds, OmniNet dive stacks) is held in shared in-memory objects, protected by `asyncio.Lock` where needed
- Periodic tick (every 2 seconds) drives NPC behavior, combat rounds, and OmniNet hazard checks
- No threading — pure cooperative multitasking

---

## 2. Core Data Models

### Character (Player)
```
engram          str         unique handle (like an engram/call-sign)
strain          enum        Eurasia | DeepBlue | Delta-K | Gen-31 | Grumman | Null | ...
mind            int 1-5
soul            int 1-5
body            int 1-5
cyber           int 1-5
knack           int         current (max = Knack score on sheet)
tough           int 1-5
wounds          int         current (max = Tough)
burn            int         current cyberburn (max = Cyber)
system_shocks   list[Body|Mind|Soul]
deus_ex         bool        refreshes each downtime
booster_saturation int      max 3 active boosters
talents         list[str]
biografts       list[str]
cyphers         list[str]
inventory       list[Item]
equipped_armor  Item|None
equipped_weapons list[Item] (max 2 hands)
unicreds        int
lifestyle       enum        Nomad|Squalor|Middle|HighSociety
location        room_id
omni_level      int|None    None = realspace; 0-5 = diving
omni_seed       str|None
is_subdued      bool
is_diving       bool        body is limp in realspace
```

### NPC
```
id              str
name            str
persona         str         system prompt for LLM
location        room_id
role            enum        Contact|Broker|Vendor|Hostile|Patcher|Civilian
quest_pool      list[Quest]
stats           dict        body/mind/soul/cyber/tough/knack for combat
is_hostile      bool
patrol_path     list[room_id]|None
dialogue_memory list[str]   recent exchanges, injected into LLM context
```

### Room
```
id              str
name            str
description     str
district        enum        Arcadia|Delmont|Downtown|Terryton|NewHorizon|Earthward|TheGrid
connections     dict[direction, room_id]
omni_node       bool        can a dive be initiated here?
scrambler       bool        hazard re-roll available (cybercafe)
items           list[Item]
npcs            list[NPC]
players         list[Character]
```

### Item
```
id              str
name            str
wt              int
item_type       enum        Weapon|Armor|Booster|Cypher|Biograft|Gear|Vehicle|CodeSlab
value           int         unicreds
dmg             int|None    weapons only
ap              int|None    armor piercing
armor_val       int|None    armor only
cyber_score     int|None    for syncable devices
damage_types    list[enum]  Ballistic|Laser|Plasma|Fusion|Melee|Energy|Immolative|Null
depleted        bool
```

### Quest
```
id              str
title           str
giver_npc_id    str
stage           int
objectives      list[str]
reward_unicreds  int
reward_items    list[Item]
reward_devpts   int
active_players  list[engram]
```

---

## 3. The Power Curve System (Dice Engine)

All task resolution uses the Neon Skies **Sling** mechanic:

```python
def sling(num_dice: int) -> bool:
    """Roll num_dice d6; succeed if any shows a 6."""
    if num_dice >= 10:
        return True   # auto-success
    if num_dice <= 0:
        return False  # auto-fail
    return any(random.randint(1, 6) == 6 for _ in range(num_dice))
```

**Contest** (opposed roll):
- Both sides Sling same pool simultaneously
- Ties: each removes one die and re-Slings until a winner or one side runs out of dice (they lose)

**Pillar selection:**
- Ad-hoc actions: Body / Mind / Soul only
- Specific mechanics (Syncs, OmniNet) use Cyber
- Sling[x] = roll x many D6

**Modifiers applied before rolling:**
- Knack spend: +2D per point
- Talents: vary (e.g., Close Combat adds +1D per Rank)
- System shocks: -1 to affected pillar score (so -1 die)
- Cyberburn: acts as penalty to Cyber-based rolls

---

## 4. Combat System

Combat enters **structured mode** (turn-based). Each tick resolves one full round.

### Turn Order
1. Whoever initiated hostilities acts first in round 1
2. After round 1, order is fixed until combat ends

### Each Turn
```
Player selects:
  MANEUVER: skirmish | hold | cover | protect <target> | flee | sync <target>
  ACTION:   attack <target> [<weapon>] | boost | equip <item> | hinder <target> | sync <target>
```

### Attack Resolution
```
Firearm:  Sling [hands_used]  (one-hand = 1 die base, two-hand = 2 die base + talent bonuses)
Melee:    Contest [Hands]     (attacker vs defender, both roll Hands = 1 or 2)

Wounds caused = weapon DMG - target armor WT
If armor type matches damage type: -1 wound further
If wounds <= 0: check armor piercing — Sling [3 x weapon_WT] (or Sling[1] if WT=0)
  - Pierce success: 1 wound regardless
  - Pierce fail:    armor holds, no wounds
```

### Maneuver Effects
| Maneuver | Effect |
|---|---|
| Skirmish | Default; no modifiers |
| Hold | +2D to your attacks; attackers targeting you with firearms get +2D |
| Take Cover | -2D to your actions; -2D to attacks targeting you |
| Protect \<ally\> | Attacks on ally redirect to you |
| Flee | Next turn: removed from combat (freeform) |
| Sync | Attempt a Sync action against combatant |

### Status Tracking
- **Subdued:** wounds = Tough score; immobile, can still be attacked
- **Dead:** begin a turn already subdued AND take a wound that turn
- **System Shock:** on receiving shock, roll D3 → 1=Body 2=Mind 3=Soul; that score -1

### NPC Combat AI
NPCs choose maneuvers/actions each round based on simple priority rules:
- HP low → Flee or cover
- Ranged weapon + distance → Hold and attack
- Melee → Skirmish and attack
- Bodyguard role → Protect their principal

---

## 5. OmniNet Dive System

The OmniNet is the game's "Matrix." Divers mentally descend through six levels (0=realspace through 5=milNet). Their physical body goes limp in realspace.

### Levels
| Level | Name | Contents |
|---|---|---|
| 0 | Realspace | Safe, encrypted, no hazards |
| 1 | underNet | Bulletin boards, job postings |
| 2 | secNet | Social media, email, engram resets |
| 3 | darkNet | Anonymous comms, illicit commerce |
| 4 | subNet | Corporate servers, bank accounts |
| 5 | milNet | Government/military secrets |

### Dive Flow (Structured Mode)
Each diver's turn:
1. **Choose maneuver:** `DIVE` | `BAIL` | `RAID` | `DUEL <engram>` | `EJECT`
2. **After Dive/Bail/Raid:** Roll D6 + current_level → consult Hazard Table
3. **Fend off hazard:** Sling [Cyber - current_level] (level is the penalty)
4. If fend-off **fails:** botch occurs

### Hazard Table
| D6+Level | Hazard | On Botch Consequence |
|---|---|---|
| 2- | Antivirus | Lose Deus Ex point |
| 3 | Diode | Lose all Knack |
| 4 | Loop | All active boosters wear off |
| 5 | Firewall | Gain one system shock |
| 6 | ICE | Direct dmg = OmniNet level |
| 7+ | Daemon | Immediately Eject |

### Botch
On any failed hazard fend-off:
1. Gain burn equal to current level
2. Hazard consequence triggers
3. Roll D6: on a 1, RCPD is alerted → Dark Horse cybercop begins pursuit

### Prayer Circles
Teammates in realspace (not diving) can act each tick to support divers:
- **Anchor:** Sling [Cyber]; if success, diver gets +1D on next Cyber roll OR hazard reduced by 1
- **Boost Up:** Administer a booster to the diver's prone body
- **Guard:** Protect the diver's physical body from realspace threats

### Eject Consequences
- Full cyberburn (burn = Cyber max)
- System shocks = level ejected from
- Any completed Raid or collected hashes are lost

### Dark Horse Pursuit
When RCPD is alerted:
- Dark Horse NPC inserted into turn order at current_level - 1
- Each round it advances one level closer (Dive maneuver)
- When "one above" the divers: Duel on next turn → Contest [Cyber], loser takes direct damage + skip turn
- Divers can escape by changing engram (level 2) or prayer circle purging their engram from RCPD systems

---

## 6. Syncs (Realspace Hacking)

Any Infused character within visual Close Proximity (~30m) of an electronic device can attempt a Sync.

### Sync Types
| Type | Target | Success |
|---|---|---|
| Spike | Infused person or vehicle | 1 direct damage |
| Reboot | Biograft or energy weapon (Cyber 4) | Target inoperable until next turn |
| Interface | Stationary electronic device | Manipulate within normal operation |

**Mechanic:** Contest [Cyber] between hacker and device/target
- Device Cyber score set by environment: Appliance=1, Residential=2, Public=3, Corporate=4, Government=5
- **Hardened** devices: max 4 dice regardless of bonuses; no Deus Ex
- Failure: 1 cyberburn to attacker

---

## 7. NPC System

### Conversational NPCs (LLM-Powered)
NPCs with dialogue use Claude API. Each NPC has:
- **Persona prompt:** personality, knowledge, secrets, faction loyalty, current mood
- **Dialogue memory:** last 10 exchanges (sliding window) injected into context
- **World state context:** current district, time of night, known quest states, player reputation
- **Response constraints:** keep in-world jargon, short replies, never break character

```
System prompt structure:
  [NPC persona and background]
  [Current world state: location, time, nearby events]
  [Quest hooks available to offer]
  [Player's current reputation with this faction]
  [Recent conversation history]
  [Rule: stay in character, use Neon Skies jargon, be concise]
```

### Quest Giver Flow
1. Player `TALK <npc>` or simply enters the same room
2. NPC greets based on reputation and time of night
3. If NPC has available quests and relationship is sufficient: drops a hook organically in dialogue
4. Player can `ASK <npc> ABOUT <topic>` to dig deeper
5. Accepting a quest: `ACCEPT JOB` in dialogue — NPC provides a seed hash and objective
6. Quest stages update as players complete objectives in realspace or on OmniNet
7. Completion: return to NPC (or designated broker), receive unicred payment and optional items/DevPts

### Quest Types
- **Extraction:** locate and retrieve a hash from the OmniNet (requires diving to specific level)
- **Delivery:** transport a code slab or physical item across districts (realspace travel + possible combat)
- **Termination:** subdue a named target NPC
- **Sabotage:** perform an Interface sync on a corporate installation
- **Reconnaissance:** reach a location and observe, report back

### Broker System
A handful of Broker NPCs maintain vetted job boards accessible at darkNet (level 3):
- Players can `DIVE` to level 1 to view the **bulletin board** (`READ BOARD`)
- Broker-Only postings require meeting the broker in realspace or darkNet first
- Brokers track player reputation — repeated failure or betrayal has consequences

### Bot NPCs (Non-quest)
Simple rule-driven NPCs that add world texture:
- **Civilians:** wander rooms, react to gunfire by fleeing
- **Vendors:** respond to `BUY`/`SELL` commands
- **Patchers:** respond to `HEAL` command (U100 per wound/burn)
- **Gang members:** hostile in their territory, patrol routes
- **RCPD Officers:** respond to visible weapons/violence, call reinforcements

---

## 8. World Map — Rook City Districts

Each district has ~8-15 rooms. Rooms have descriptions themed to the district.

| District | Vibe | Key Locations |
|---|---|---|
| Arcadia | Wealthy, uptown | Corporate towers, high-end shops, RCPD HQ |
| Delmont | Middle class | Patcher clinics, gear shops, cafes |
| Downtown | Commercial | Bulletin board cybercafe, broker offices |
| Terryton | Working class | Gang territory, black markets, chop shops |
| New Horizon | Industrial fringe | Factories, MSM recyclers, warehouses |
| Earthward | Underground | The club (main hub), tunnels, hacker dens |
| The Grid | OmniNet launch | Satellite array (narrative only) |

Rooms with `scrambler=True` (cybercafes, hacker dens) allow OmniNet hazard re-rolls.

---

## 9. Economy & Downtime

### Unicreds
- All transactions in unicreds (stored as hashes, can be encrypted)
- Upkeep costs deducted at start of each in-game day: lifestyle + weapons + vehicle
- Failing to pay upkeep degrades equipment availability

### Purchasing
- `BUY <item>` at vendor NPCs
- Items sell for half price
- Vehicles sell for one-tenth

### Downtime Actions (end of each in-game night cycle, ~2 real hours)
Players choose **3 downtime actions** per night; **Sleep is mandatory**:
- **Sleep:** full recovery — all wounds/burn/shocks cleared, Knack and Deus Ex restored
- **Code:** Sling [Mind + IN THE ZONE]; success = install Cyber-score cyphers into neuralnet
- **Day Job:** earn unicreds equal to lifestyle upkeep cost
- **Garage:** restore vehicle Frame to max; modify gun emplacements
- **Scavenge:** D6 ± SCAVENGER rank → unicred gain table; Nomad +U25 bonus
- **Party:** Sling [3×Soul + SOCIALITE]; High Society auto-succeeds
- **Train:** spend accumulated DevPts on talent ranks
- **Heal:** auto-patcher at U100/wound/burn, partial if insufficient funds

### DevPoints
- Earned from quest completions and significant in-game achievements
- Spent to increase talent ranks (no hard levels — horizontal progression)

---

## 10. Character Creation (On Login)

New players walk through a guided creation flow:

```
1. Choose engram (handle) — unique across the MUD
2. Choose strain (7 options, each gives minor stat bump):
     Eurasia:  +1 Tough, +1 EquipWT
     DeepBlue: +3 DevPts, +1 Cyber
     Delta-K:  +1 EquipWT, +1 Knack
     Gen-31:   +3 DevPts, +1 Knack
     Grumman:  +3 DevPts, +1 Tough, immune to Datastorms
     Null:     no neuralnet; cannot dive or sync; immune to cyberburn/system shock
     Skora:    +1 Soul
3. Distribute DevPoints (20 pts) across starting talents
4. Choose lifestyle (Nomad/Squalor/Middle/HighSociety) — sets upkeep and home storage
5. Starting gear: 2 weapons, 1 armor, 1 vehicle, boosters up to U2000 budget
6. Choose 2 starting cyphers (if Cyber >= 2)
7. Choose 1 biograft (if Soul >= 1)
8. Description: alts (physical mutations), background blurb
```

Premade archetypes offered as shortcuts:
- **The Gunner** (Burke-type): heavy weapons, Tinkerer, Stunt Driver
- **The Diver** (Sigmond-type): high Cyber, Netsage, Clean Coder
- **The Blade** (Dinah-type): melee, Duelist, Field Medic
- **The Face** (Jax-type): Charismatic, Insightful, Passive Income

---

## 11. Command Reference (Player-Facing)

Commands marked ✅ are implemented. Commands marked 🔲 are planned but not yet built.

### Navigation ✅
```
LOOK / L                     — describe current room
GO <direction> / N S E W U D — move between rooms
MAP                          — district overview
WHO                          — list connected players and locations
```

### Interaction ✅
```
SAY <message>                — speak to room
TELL <engram> <message>      — private message (neuralnet ping)
TALK <npc>                   — open NPC dialogue (LLM-powered for key NPCs)
ASK <npc> ABOUT <topic>      — targeted NPC question
JOBS                         — list active quests and current stage
ACCEPT <quest_id>            — accept a quest by ID
COLLECT <quest_id>           — collect reward for completed quest
TAKEJOB <job_id>             — take a job from the bulletin board
```

```
HASH <engram> <message>      — 🔲 encrypted player-to-player message (not implemented)
```

### Character ✅
```
SHEET / SCORE / STAT         — display character sheet (stats, equipped, talents, grafts, cyphers)
INVENTORY / INV / I          — list carried items and unicreds
EQUIP <item>                 — equip weapon or armor from inventory
UNEQUIP <item>               — unequip and return to inventory
TAKE <item>                  — pick up item from room floor
DROP <item>                  — drop item to room floor
BUY <item>                   — buy from vendor NPC in room
SELL <item>                  — sell to vendor NPC in room
BOOST <booster>              — consume a booster (10-min duration, wear-off check)
INSTALLGRAFT <item>          — install a biograft from inventory (cap = Soul + ONE WITH THE MACHINE)
REMOVEGRAFT <item>           — uninstall a biograft back to inventory
INSTALLCYPHER <item>         — load a cypher into neuralnet (cap = Mind + ONE WITH THE MACHINE)
REMOVECYPHER <item>          — unload a cypher back to inventory
SPEND <talent>               — spend 1 DevPt to increase a talent rank
HEAL                         — pay patcher in room to treat wounds/burn (U100 each)
DOWNTIME                     — enter downtime menu (REST/CODE/SCAVENGE/PARTY/HEAL/TRAIN)
```

### Combat ✅
```
ATTACK <target>              — initiate combat / attack during combat
MANEUVER <type>              — skirmish | hold | cover | protect <name> | flee
HINDER <target>              — Contest[Body] to impose -3D on target's next attack
SYNC <spike|reboot|interface> <target>  — realspace hacking actions
KNACK                        — spend 1 Knack point (+2D on next Sling)
DEUSEX                       — spend Deus Ex to re-attempt last failed Sling
```

### OmniNet ✅
```
STARTDIVE <seed>             — begin an OmniNet dive (requires omni_node room)
DIVE                         — descend one level (triggers hazard check)
BAIL                         — ascend one level (triggers hazard check; exits at level 0)
RAID <objective>             — execute objective at current level (triggers hazard check)
DUEL <engram>                — Contest[Cyber] vs another diver at same level
EJECT                        — emergency disconnect (full cyberburn + level shocks)
LEVEL                        — display current level name and description
ANCHOR <diver_engram>        — (prayer circle) Sling[Cyber] → +1D on diver's fend-off
PURGE <diver_engram>         — (prayer circle) Sling[Cyber+ACE HACK] → clear Dark Horse
BOARD                        — view bulletin board (public at L1; broker board at L3)
```

### Admin ✅
```
SHUTDOWN                     — graceful server shutdown (admin engram only)
NPCSPAWN <id> <room>         — spawn an NPC instance into a room
SETSTAT <engram> <stat> <n>  — admin stat override
```

---

## 12. File & Module Structure

```
neonskies/
  server.py               — asyncio TCP server, connection handler, main loop
  world.py                — room definitions, world loader
  character.py            — Character dataclass, save/load, creation flow
  npc.py                  — NPC base class, Bot subclass, LLMNpc subclass
  combat.py               — structured mode turn manager, attack/maneuver resolution
  omninet.py              — dive state machine, hazard table, Dark Horse logic
  syncs.py                — Spike/Reboot/Interface resolution
  dice.py                 — sling(), contest(), d6(), d3(), d2() helpers
  economy.py              — buy/sell, upkeep, unicred transfer
  quests.py               — Quest dataclass, stage manager, broker boards
  downtime.py             — end-of-night cycle, downtime action handler
  items.py                — Item definitions, equipment catalog
  llm.py                  — Claude API wrapper, NPC dialogue, context builder
  db.py                   — aiosqlite schema, read/write helpers
  ansi.py                 — color codes, room description formatter
  config.py               — port, DB path, API key, tick rate
  data/
    rooms.json            — room definitions (19 rooms across 7 districts)
    npcs.json             — NPC definitions and personas (30+ NPCs)
    items.json            — item catalog (60+ items incl. 34 biografts, 9 cyphers, 8 vehicles)
    quests.json           — quest templates (17 quests: 8 standalone + 9 campaign)
    campaigns.json        — campaign definitions (3 campaigns)
  tests/
    conftest.py           — shared fixtures (catalog, world, NPCs loaded once)
    test_dice.py          — sling/contest/hazard_roll
    test_character.py     — stats, damage, healing, shocks, inventory, serialisation
    test_items.py         — catalog, clone, roundtrip, field validation
    test_world.py         — room graph, navigation, player tracking, flags
    test_economy.py       — transfer, sell_value, equip, upkeep, investor
    test_combat.py        — resolve_attack, Combatant, CombatSession
    test_omninet.py       — hazard lookup, dive maneuvers, cypher bonuses, botch
    test_syncs.py         — spike/reboot/interface, cypher bonuses, freeform sync
    test_quests.py        — registry, accept/advance/collect flow (async, tmp DB)
    test_downtime.py      — rest/code/scavenge/heal/party, lifestyle effects
    test_partial_impls.py — CODE item drop, PURGE prayer circle
```

---

## 13. Implementation Phases

### Phase 1 — Foundation ✅ COMPLETE
- asyncio Telnet server, player connect/disconnect
- Room graph with navigation (LOOK, GO, N/S/E/W/U/D)
- Character creation and persistence (SQLite via aiosqlite)
- SAY, TELL, WHO commands
- ANSI color formatting throughout
- MAP command with district overview
- Clean EOF/disconnect handling

### Phase 2 — Core Mechanics ✅ COMPLETE
- Full dice engine: sling(), contest(), hazard_roll(), d6/d3/d2
- Auto-success at 10+ dice, auto-fail at 0
- Knack spend (+2D), Deus Ex (re-attempt), system shock (pillar -1)
- Cyberburn tracking (effective_cyber = cyber - burn)
- Wounds, subdued state, full_heal
- Booster saturation (max 3 active), wear-off with Junkie talent check

### Phase 3 — Combat ✅ COMPLETE
- Structured turn-based CombatSession per room
- Maneuvers: skirmish / hold / cover / protect / flee
- Firearm attacks: Sling[hands + talent + maneuver bonuses]
- Melee attacks: Contest[body], talent bonuses (CLOSE COMBAT)
- Armor reduction, type-match -1, armor piercing Sling on 0 wounds
- Hinder action: Contest[body] → -3D on target's next attack
- GRITTY talent: Sling[rank] to ignore a wound on receipt
- Loot drop on NPC defeat
- Bot NPC AI: priority rules (flee low HP / hold+ranged / skirmish+melee)

### Phase 4 — OmniNet Diving ✅ COMPLETE
- DiveSession state machine per diver (DIVE/BAIL/RAID/DUEL/EJECT)
- Hazard table: D6 + level → Antivirus/Diode/Loop/Firewall/ICE/Daemon
- Fend-off: Sling[Cyber - level + CLEAN CODER rank]
- Botch: burn = level, consequence, 1-in-6 RCPD alarm
- Dark Horse: spawns at level-1 on alarm, advances each tick, Duels at same level
- Prayer circle: ANCHOR (Sling[Cyber] → +1D on diver's next fend)
- Prayer circle: PURGE (Sling[Cyber + ACE HACK] → clear Dark Horse track)
- Scrambler rooms: re-roll hazard once
- NETSAGE talent: reduce hazard roll by D[rank]
- Bulletin board: public jobs at underNet (level 1); broker jobs at darkNet (level 3)
- Cypher bonuses (one-use, consumed on trigger):
  - rootKit: +3D on fend-off vs AntiVirus or Daemon
  - powerShell: -3 to hazard roll
  - endSub: +3D on fend-off vs Loop or Firewall
  - nodeJump: +3D on fend-off vs Diode or ICE
  - coldBoot: clear 1 cyberburn after Raid success
  - battleMacro: +2D on Duel maneuvers

### Phase 5 — Syncs ✅ COMPLETE
- Spike: Contest[Cyber] → 1 direct damage; failure = 1 cyberburn to attacker
- Reboot: Contest[Cyber] → target inoperable next turn; failure = 1 cyberburn
- Interface: Contest[Cyber] → device control; failure = 1 cyberburn
- Freeform Interface sync (non-combat): SYNC <device> <environment>
- Device Cyber by environment: appliance=1 / residential=2 / public=3 / corporate=4 / government=5
- Cypher bonuses (one-use, consumed on trigger):
  - mindLance: +3D on Spike
  - biosFlash: +3D on Reboot
  - bitFlip: +3D on Interface (combat and freeform)
- Hardened flag: stubbed in code (hardened=False default); not yet data-driven per device

### Phase 6 — NPC Intelligence & Quests ✅ COMPLETE
- LLM-powered dialogue: claude-sonnet-4-6, 12-second timeout, fallback replies
- Persona prompts per NPC; sliding 12-message context window; 40-message DB memory
- Reputation system: -10 to +10 per (npc_id, engram); labels from Hostile to Trusted
- Quest hook injection into NPC context when player qualifies
- 6 quest chains: Engram Extraction, Pillar to Fall, Industrial Secrets,
  The People's Medicine, Poison Within, How Deep Goes The Rabbit Hole
- Quest stages with completion_key triggers (RAID objectives, TALK deliveries)
- Broker NPCs (Tess, Felix) with broker-only quests
- TALK / ASK / ACCEPT / JOBS / COLLECT / TAKEJOB commands
- Vendor NPCs: BUY/SELL with item catalog, patcher HEAL (U100/wound/burn)
- Bot NPC patrol via on_tick() with patrol_path lists
- 10 LLM NPCs, 12 bot NPCs across all districts
- Quest types implemented: Extraction, Delivery; Termination and Sabotage are
  referenced in quest content but not enforced as distinct mechanics

### Phase 7 — Economy & Downtime ✅ COMPLETE
- Unicred transfer, sell (half price / vehicles tenth), vendor buy
- Upkeep: lifestyle + weapon + armor costs deducted at downtime
- PASSIVE INCOME talent: reduce upkeep U50/rank
- INVESTOR talent: D3 each downtime — on 1 lose U100, else gain rank×U200
- **3-action downtime** (one mandatory Sleep):
  - SLEEP: full recovery — all wounds/burn/shocks, Knack, Deus Ex, saturation reset
  - CODE: Sling[Mind + IN THE ZONE bonus]; success installs Cyber-score cyphers into neuralnet
  - DAY JOB: earn unicreds equal to lifestyle upkeep
  - GARAGE: restore vehicle frame (placeholder)
  - SCAVENGE: D6 ± SCAVENGER rank → unicred gain table; Nomad +U25 bonus
  - PARTY: Sling[3×Soul + SOCIALITE bonus]; High Society auto-succeeds
  - HEAL: auto-patcher at U100/wound/burn, partial if insufficient funds
  - TRAIN: redirects player to SPEND command
- Lifestyle benefits: Middle auto-cures 1 shock; High Society Party auto-succeeds
- Gear encumbrance: equip_wt = body + strain_bonus; checked on EQUIP

### Phase 7B — Biografts & Cyphers ✅ COMPLETE (added beyond original scope)
- 8 biograft items: Subdermal Plating, Reflex Booster, Neural Amplifier, Pain Editor,
  Bone Lacing, Synapse Weave, Lung Filter, Adrenal Pump
- **9 cypher items (one-time use):** rootKit, powerShell, endSub, coldBoot, bitFlip,
  mindLance, biosFlash, nodeJump, battleMacro
- Cyphers consumed on trigger (not permanent passives); correct effect per type
- INSTALLGRAFT / REMOVEGRAFT: capacity = Soul + ONE WITH THE MACHINE rank
- INSTALLCYPHER / REMOVECYPHER: capacity = Mind + ONE WITH THE MACHINE rank
- Null strain correctly blocked from installing grafts or cyphers
- Character sheet shows installed grafts and cyphers with capacity
- Character creation: choose up to 2 starting cyphers (if Cyber≥2) and 1 starting
  biograft (if Soul≥1), both capped by capacity
- Vendor availability: Scratch (black market) sells 3 grafts; Lisette sells 5 grafts

### Phase 11 — Pre-Playtest Polish ✅ COMPLETE
- ✅ Tutorial system (7 stages, command hook at dispatch end)
- ✅ Three full campaigns with quest chains, prereqs, unlock gates, faction rewards
- ✅ Biograft mechanical integration (grafts.py) — all rulebook graft effects wired into combat/syncs/omninet/downtime
- ✅ Faction reputation system: tracking, display (REPUTATION), quest application, NPC gate (vendor -2, dialogue -3), PARTY downtime applies rep choice
- ✅ Party system (runtime PARTIES dict, full invite/accept/leave/list flow)
- ✅ SLING freeform command with keyword graft detection
- ✅ EMPFLARE / BLASTPODS commands for combat/field biograft triggers
- ✅ Standalone quest faction_rewards on all 8 non-campaign quests
- ✅ PASSIVE INCOME talent wired into pay_upkeep (was defined but never called)
- ✅ HELP text updated to include all new commands
- ✅ ACTIVE_SESSIONS stale refs replaced with SESSION_MAP throughout

### Phase 8 — World Content 🔲 IN PROGRESS
**Done:**
- 19 rooms across all 7 districts with ANSI-formatted descriptions
- All rooms connected with valid bidirectional (or intentional one-way) exits
- omni_node and scrambler flags set correctly
- 22 NPCs placed across districts with personas and quest hooks
- 6 quest chains covering all OmniNet levels (1–5)

**Remaining:**
- Room count is thin: 19 total vs. plan target of 8-15 per district (~56-105)
  - Earthward: 6 rooms (target 8-15)
  - Terryton: 4 rooms (target 8-15)
  - Downtown: 3 rooms (target 8-15)
  - Delmont: 2 rooms (target 8-15)
  - Arcadia: 2 rooms (target 8-15)
  - New Horizon: 1 room (target 8-15)
  - The Grid: 1 room (narrative only — acceptable)
- Datastorm events: random affliction for non-Grumman Infused (not implemented)
- In-game news via secNet: level 2 RAID should surface procedural news items (not implemented)
- Quest types: Termination-primary and Sabotage-primary quest chains not yet written

### Phase 9 — Remaining Systems ✅ COMPLETE
All critical rulebook corrections and original Phase 9 items implemented:
- ✅ Vehicle chase: complete rewrite to Floor It/Swerve/Brakes RPS mechanic
- ✅ Cyphers: one-time use with correct per-type effects (not permanent passives)
- ✅ Downtime: 3-action system with mandatory Sleep (full recovery action)
- ✅ Awakened flag: set on subdued-while-diving event in omninet._botch
- ✅ HASH command: MD5 tag-based encrypted messaging
- ✅ Civilian flee: on_tick() checks ACTIVE_COMBATS and exits room
- ✅ RCPD reinforcement: guard on_tick() adds backup at round 2
- ✅ Hardened nodes: arcadia_server flagged in rooms.json; syncs cap at 4 dice
- ✅ Admin commands: SETSTAT (attribute override), NPCSPAWN (spawn to room)
- ✅ Archetype shortcuts: Gunner/Diver/Blade/Face presets at creation

### Phase 10 — Rulebook Gap Corrections ✅ COMPLETE
Discovered during comprehensive rulebook review (v1.7, March 2026):

#### HIGH Priority ✅ COMPLETE
- ✅ **Awakened mechanic:** Trigger on first entering subdued (take_wound sets awakening_pending).
  Sling[1 + NATURAL SPARK×3D]. Success: 3D3+1 DevPts + full recovery + awakened=True.
  Fail with 1 in results: cybernecrosis (instant death). No 1: just subdued.
  File: awakened.py. Called from combat.py, omninet.py, vehicle_chase.py.

- ✅ **Psionic Talents:** All 6 implemented in psionics.py, routed via _do_psionic in server.py.
  Added to TALENTS_DB. PRECOGNITION fires at downtime Sleep.
  Commands: EMPATHY | KINETICISM <target> | PRECOGNITION | SYMPATHETICISM [target] |
  TELEKINESIS <object> | TRANSLOCATION [targets...]

- ✅ **Biografts:** 34 grafts now in items.json (was 8). All rulebook grafts added.

#### MEDIUM Priority ✅ COMPLETE
- ✅ **Character creation fixes:**
  - Starting DevPoints = 20 (Character.dev_pts default); strain bonuses additive
  - Strain corrections: DeepBlue (+3 DevPts, +1 Cyber, cyber cap bonus); Gen-31 (+3 DevPts, +1 Knack); Grumman (+3 DevPts, +1 Tough, datastorm immune)
  - Starting gear: grafts = Soul count, cyphers = Mind count, 3× Kickstart booster, 2 MSM

- ✅ **Talent actions requiring MSM** — `talent_actions.py` + server dispatch (MEDIC/CHEMIST/ROCKER/THERAPIST/TINKERER commands):
  - FIELD MEDIC: expend 1 MSM + Sling[3×Body] → heal Ranks wounds on target
  - CHEMIST: expend 1 MSM + Sling[3×Mind] → create Ranks Kickstart doses
  - ROCKER: expend 1 MSM + Sling[3×Soul] → allies in room +Ranks rocker_bonus until next roll
  - THERAPIST: expend 1 MSM + Sling[3×Soul] → cure Ranks system shocks on target
  - TINKERER: expend 1 MSM + Sling[3×Mind] → modify weapon/armor ≤ Ranks WT (narrative)

- ✅ **HAGGLER fix:** `economy.sell_value(item, char)` — Sling[Ranks×Soul] → full price on success, quarter price on fail

- ✅ **Vehicle data model:** 8 vehicles in items.json with frame/cyber_score fields. Value = Frame × Cyber × 2000. Bike rule noted in description.

#### LOW Priority ✅ COMPLETE
- ✅ **MSM resource tracking:** `add_msm()` method enforces carry cap 5. `RECYCLE <item>` command costs U10, converts WT → MSM.
- ✅ **INVESTOR talent:** Verified — fires at downtime end (correct per spec).
- ✅ **Vehicle chase — Bike rule:** `is_bike` property (Frame ≤ 3); message shown each round.
- ✅ **battlemacro cypher:** Consumed on use in `maneuver_duel`.

### Test Suite ✅ COMPLETE (added beyond original scope)
- 265 tests across 11 modules, all passing
- `pytest` + `pytest-asyncio` (asyncio_mode=auto)
- Async tests use tmp SQLite DB via config.DB_PATH fixture override
- All critical game paths covered: dice, character, items, world, economy, combat,
  OmniNet, syncs, quests, downtime, partial implementations

---

## 14. Key Design Decisions

**No leveling:** Progression is purely horizontal via DevPoints and talent ranks, faithful to the source material.

**Classless:** No archetypes enforced post-creation. Anyone can attempt any action; talent ranks and pillar scores determine probability.

**Diegetic economy:** Unicreds, upkeep, and gear depletion are tracked mechanically — players must engage with the economy to survive.

**NPC memory is per-session:** LLM context windows are per-connection. Long-term NPC memory of player actions is stored in DB and injected as a summary at conversation start. Last 40 messages stored, last 12 injected into Claude context.

**Prayer circles are mechanical:** When a player is diving, their party members see realspace prompts and can issue ANCHOR/PURGE commands. ANCHOR provides +1D on the diver's next hazard fend-off. PURGE (Sling[Cyber + ACE HACK]) clears an active Dark Horse track. Both are implemented.

**Null characters are valid:** Players who choose the Null strain (no neuralnet) cannot dive, sync, or install cyphers/biografts, but are immune to all cyberburn and system shock.

**Cyphers are one-time use:** Installed in neuralnet (max = Mind score), triggered alongside specific actions, then consumed/deleted. Cannot exceed Mind score installed at one time. Effects: mindLance +3D Spike, biosFlash +3D Reboot, bitFlip +3D Interface, powerShell -3 hazard roll, endSub +3D vs Loop/Firewall, nodeJump +3D vs Diode/ICE, rootKit +3D vs AntiVirus/Daemon, coldBoot clears 1 burn on Raid.

**Biografts are fully mechanical:** All 34 grafts have wired effects via `grafts.py`. Passive effects apply automatically (armor bonus, cyber bonus, wound reduction). Per-combat effects (adrenal_pump first-attack, mev_reflector, snapfire_reflex) are tracked via `char.combat_grafts_used` and reset at combat end. Once-per-dive effects (pain_editor, obfuscater) and once-per-downtime effects (emp_flare) use dynamic `_flag` attributes on Character. Active commands: EMPFLARE, BLASTPODS.

**The Awakened (Phase 9):** Psionic talents (NATURAL SPARK) exist in the rulebook. The awakening trigger (near-death while diving) and associated mechanics are planned for Phase 9 alongside vehicle chases and hardened device data.

**Vehicle chases (implemented):** Rock-paper-scissors maneuver system — Floor It (beats Brakes), Swerve (beats Floor It), Brakes (beats Swerve). Winner Slings[vehicle Frame]; any 6 = 1 damage to loser. Chase ends at 0 Frame or 3 Floor It uses (escape). STUNT DRIVER talent: change maneuver Ranks times between turns.