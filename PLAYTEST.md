# Neon Skies MUD — Playtest Guide

---

## Starting the Server

**1. Set your API key** (enables LLM-powered NPC dialogue — optional but strongly recommended):
```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

**2. Start the server:**
```bash
cd /Users/yoni.schultz/neonskies
./start.sh
```

The script creates `.venv`, installs dependencies, and starts the server on port 4000.
Or manually:
```bash
.venv/bin/python server.py
```

**3. Connect** (each player opens a separate terminal):
```bash
telnet localhost 4000
```

For a MUD client with better UX: [Mudlet](https://www.mudlet.org/) or [TinTin++](https://tintin.mudhalla.net/) — connect to `localhost:4000`.

---

## Admin Access

Log in with engram `admin` for a privileged session. Admin commands:

```
SETSTAT <engram> <stat> <value>   — override any numeric stat mid-session
NPCSPAWN <npc_id> <room_id>       — move an NPC to a room
SHUTDOWN                          — graceful server stop
```

Useful mid-playtest adjustments:
```
SETSTAT yoni unicreds 5000
SETSTAT yoni dev_pts 50
SETSTAT yoni wounds 0
```

---

## Suggested First-Session Flow

### Character Creation
- Choose an engram (your handle)
- Pick a strain — each gives a stat bump:
  - `Eurasia` — +1 Tough, +1 EquipWT (tanky)
  - `DeepBlue` — +3 DevPts, +1 Cyber (diver)
  - `Delta-K` — +1 EquipWT, +1 Knack (versatile)
  - `Gen-31` — +3 DevPts, +1 Knack (talent-focused)
  - `Grumman` — +3 DevPts, +1 Tough, datastorm immune (durable diver)
  - `Null` — no neuralnet; cannot dive/sync; immune to cyberburn & system shock
  - `Skora` — +1 Soul (social/grafts)
- Spend 20 DevPts on starting talents
- Choose lifestyle (Squalor is fine to start)
- Pick up to 2 starting cyphers (if Cyber ≥ 2) and 1 starting biograft (if Soul ≥ 1)

### Tutorial
```
TUTORIAL        — show tutorial hints and current stage
TUTORIAL SKIP   — skip the tutorial entirely
```
The tutorial fires prompts automatically as you use commands for the first time.

### Core Loop (suggested order)
1. `LOOK` — get your bearings in Earthward Hub
2. `GO DOWN` — move to Broken Wings (the main contact hub)
3. `TALK ember` — speak to Ember (LLM NPC, quest giver)
4. `ACCEPT job_extraction_01` — take your first job
5. `JOBS` — confirm it's active; see current objective
6. Navigate to a room with an OmniNet node
7. `STARTDIVE <seed>` — begin a dive
8. `DIVE` to descend levels; `RAID <objective>` to complete objectives
9. Return to Ember; `COLLECT job_extraction_01` to claim reward
10. Check `REPUTATION` — see if faction standing changed
11. `DOWNTIME` — end the session: REST, SCAVENGE, CODE, etc.

---

## Key Commands to Test

### Navigation
```
LOOK / L              — describe room
N S E W U D           — move
MAP                   — district overview
WHO                   — players online and locations
```

### Character
```
SHEET                 — full character sheet
INVENTORY / INV       — items and unicreds
SPEND <talent>        — increase talent rank (costs 1 DevPt)
REPUTATION / REP      — show faction standing
```

### Economy
```
BUY <item>            — purchase from vendor in room
SELL <item>           — sell (HAGGLER talent applies: Sling[Ranks×Soul] for full price)
RECYCLE <item>        — convert item WT → MSM (costs U10; carry cap 5)
```

### Combat
```
ATTACK <target>       — initiate or continue combat
MANEUVER <type>       — skirmish | hold | cover | protect <name> | flee
HINDER <target>       — Contest[Body] → -3D on target's next attack
KNACK                 — spend 1 Knack point for +2D on next roll
DEUSEX                — re-attempt a failed Sling (once per session)
SYNC <spike|reboot|interface> <target>   — realspace hacking
```

### OmniNet
```
STARTDIVE <seed>      — start a dive (must be in omni_node room)
DIVE / BAIL           — descend / ascend one level
RAID <objective>      — execute objective at current level
DUEL <engram>         — Contest[Cyber] vs another diver
EJECT                 — emergency exit (cyberburn + shocks)
LEVEL                 — show current level info
ANCHOR <engram>       — prayer circle: +1D on diver's next fend-off
PURGE <engram>        — prayer circle: Sling[Cyber+ACE HACK] to clear Dark Horse
BOARD                 — view job board (underNet L1; broker board darkNet L3)
TAKEJOB <id>          — take a job from the board
```

### Quests & Campaigns
```
JOBS / QUESTS         — list active quests and current objectives
ACCEPT <quest_id>     — accept a quest
COLLECT <quest_id>    — collect reward for completed quest
JOURNAL               — show campaign progress (locked/in-progress/complete)
```

### Social
```
PARTY CREATE          — start a party
PARTY INVITE <engram> — invite a player
PARTY ACCEPT          — accept an invitation
PARTY LEAVE           — leave your party
PARTY LIST            — show party members and status
SAY <message>         — speak to room
TELL <engram> <msg>   — private message
HASH <engram> <msg>   — encrypted tell
```

### Downtime (3 actions per night; SLEEP mandatory)
```
DOWNTIME              — open downtime menu
  SLEEP               — full recovery: wounds, burn, shocks, Knack, Deus Ex
  CODE                — Sling[Mind] → compile cyphers
  DAY JOB             — earn unicreds = lifestyle upkeep
  SCAVENGE            — D6 → unicred table (SCAVENGER talent adjusts)
  PARTY               — Sling[3×Soul] → +1 faction rep of your choice
  HEAL                — auto-patcher at U100/wound+burn
  TRAIN               — redirects to SPEND
  GARAGE              — restore vehicle frame
```

### Talents (MSM-consuming; use RECYCLE to get MSM)
```
MEDIC [target]        — Sling[3×Body] → heal Ranks wounds
CHEMIST               — Sling[3×Mind] → create Ranks Kickstart boosters
ROCKER                — Sling[3×Soul] → allies +Ranks on next roll
THERAPIST [target]    — Sling[3×Soul] → cure Ranks system shocks
TINKERER <item>       — Sling[3×Mind] → modify weapon/armor (WT ≤ Ranks)
```

### Biograft Triggers
```
EMPFLARE              — once per downtime: 2 cyberburn to all Infused in room
BLASTPODS             — once per combat (subdued only): 1 direct wound to all in room
```

### Freeform Sling
```
SLING <pillar> [description]
```
Rolls a freeform Sling with relevant graft bonuses auto-detected by keyword:
- "stealth / hide / sneak" → enviromelder +3D
- "social / charm / persuade / intimidate" → vanity_mod +1D
- "perception / spot / detect" → watchdog_servo +2D
- "athletic / jump / climb / sprint" → explosive_knee_braces +2D
- "disguise / impersonate" → masque +3D
- Mind slings also get synapse_weave +1D
- All slings: adrenadendrites +1D when Knack = 0

### Awakened (Psionic Talents — post-Awakening only)
```
EMPATHY               — know thoughts of Ranks people in Close Proximity
KINETICISM <target>   — deal Ranks direct damage
SYMPATHETICISM [tgt]  — heal [Ranks]D6 wounds on chosen targets
TELEKINESIS <obj>     — move object up to ~30m
TRANSLOCATION         — teleport self + Ranks others
PRECOGNITION          — (fires at SLEEP) gain extra Deus Ex
```

---

## What to Watch For

### Mechanics to verify
- [ ] Quest stage advancement — completion_key triggers must fire on the right actions (RAID, TALK, etc.)
- [ ] Faction rep feedback after COLLECT — should show `[Faction rep +1] → Friendly (+1)`
- [ ] Vendor refusal at rep ≤ -2 and NPC dialogue block at rep ≤ -3
- [ ] Cypher consumed on use (battlemacro, rootkit, etc.)
- [ ] Biograft per-combat tracking resets after combat ends
- [ ] PASSIVE INCOME reducing lifestyle upkeep at downtime
- [ ] INVESTOR rolling at downtime end (if talent owned)
- [ ] PARTY downtime action applying chosen faction rep

### LLM NPC quality
Key LLM NPCs to interact with:
- **Ember** (Broken Wings, Earthward) — contact, Dawnbreaker campaign giver
- **Netsage Vera** (The Burrow, Earthward) — deep-net specialist, quest giver
- **Broker Tess** (Broker's Den, Downtown) — darkNet broker-only jobs
- **Broker Felix** (Felix's Office, Downtown) — corporate espionage broker
- **RCPD Detective Crane** (Downtown Junction) — law enforcement perspective
- **Worker Union Rep Marta** (New Horizon Factory) — worker faction contact
- **Valkyrie Harlow** (Arcadia Plaza) — Valkyrie campaign giver

### Known thin areas
- Room count is low (19 total vs. target 56–105) — world feels small
- No procedural secNet news yet at Level 2 RAID
- RCPD faction-hostile patrols not yet spawned dynamically
- TRANSFER command listed in README but not implemented (unicred transfers are peer-to-peer narrative only)

---

## Campaign Entry Points

| Campaign | First Quest ID | NPC | Location |
|---|---|---|---|
| The Dawnbreaker Protocol | `db_act1_dead_channel` | Ember | Broken Wings, Earthward |
| Blitzer Rising | `bz_act1_the_count` | Blitzer Captain (Jax) | Blitzer Command, Terryton |
| The Valkyrie Protocols | `vk_act1_ghost_signal` | Valkyrie Harlow | Arcadia Plaza |

To jump straight into a campaign during playtesting:
```
ACCEPT db_act1_dead_channel
```
(Prerequisites are only enforced for subsequent acts, not the first.)

---

## NPC IDs (for NPCSPAWN admin command)

```
ember               netsage_vera        broker_tess         broker_felix
plant_foreman       patcher_lisette      blitzer_captain     news_editor
valkyrie_harlow     rcpd_detective      worker_union_rep    scratch_vendor
```

## Room IDs (for NPCSPAWN or SETSTAT location)

```
earthward_hub       broken_wings        the_burrow          tunnel_junction
downtown_junction   brokers_den         felix_office        newsroom
delmont_clinic      delmont_market      terryton_alley      terryton_deep
worker_blocks       blitzer_command     arcadia_plaza       arcadia_tower
arcadia_server      new_horizon_factory the_grid
```
