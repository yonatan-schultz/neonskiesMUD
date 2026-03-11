"""Quest system — templates, registry, stage management, campaign linking."""

from __future__ import annotations
import json, os
from dataclasses import dataclass, field
from typing import Optional
import db

QUEST_REGISTRY: dict[str, "Quest"] = {}
CAMPAIGN_REGISTRY: dict[str, "Campaign"] = {}


@dataclass
class QuestStage:
    description: str
    objective: str          # human-readable task
    completion_key: str     # key used to mark it done programmatically


@dataclass
class Campaign:
    id: str
    title: str
    description: str
    entry_quest_id: str     # first quest in the chain


@dataclass
class Quest:
    id: str
    title: str
    giver_npc_id: str
    hook_hint: str          # hint the NPC can drop naturally
    stages: list[QuestStage]
    reward_unicreds: int = 0
    reward_item_ids: list = field(default_factory=list)
    reward_dev_pts: int = 0
    broker_only: bool = False
    omni_level_required: int | None = None
    # Campaign linking
    campaign_id: str | None = None
    prerequisite_quest_id: str | None = None    # must be completed to accept
    unlocks_quest_ids: list = field(default_factory=list)  # auto-unlocked on completion
    # Faction reputation changes on completion {faction: delta}
    faction_rewards: dict = field(default_factory=dict)

    def stage(self, n: int) -> Optional[QuestStage]:
        if 0 <= n < len(self.stages):
            return self.stages[n]
        return None

    def is_complete(self, stage: int) -> bool:
        return stage >= len(self.stages)


def load_quests(path: str | None = None) -> None:
    if path is None:
        path = os.path.join(os.path.dirname(__file__), "data", "quests.json")
    with open(path) as f:
        data = json.load(f)
    for d in data:
        stages = [QuestStage(**s) for s in d.pop("stages", [])]
        q = Quest(stages=stages, **d)
        QUEST_REGISTRY[q.id] = q


def load_campaigns(path: str | None = None) -> None:
    if path is None:
        path = os.path.join(os.path.dirname(__file__), "data", "campaigns.json")
    if not os.path.exists(path):
        return
    with open(path) as f:
        data = json.load(f)
    for d in data:
        c = Campaign(**d)
        CAMPAIGN_REGISTRY[c.id] = c


def get_quest(quest_id: str) -> Optional[Quest]:
    return QUEST_REGISTRY.get(quest_id)


async def accept_quest(engram: str, quest_id: str) -> tuple[bool, str]:
    q = QUEST_REGISTRY.get(quest_id)
    if q is None:
        return False, "Unknown quest."
    stage = await db.get_quest_stage(engram, quest_id)
    if stage is not None:
        return False, "Quest already active."
    # Check prerequisite
    if q.prerequisite_quest_id:
        prereq_stage = await db.get_quest_stage(engram, q.prerequisite_quest_id)
        if prereq_stage is None or prereq_stage < 9999:
            prereq = QUEST_REGISTRY.get(q.prerequisite_quest_id)
            prereq_title = prereq.title if prereq else q.prerequisite_quest_id
            return False, f"You must complete '{prereq_title}' first."
    await db.start_quest(engram, quest_id)
    stage_desc = q.stages[0].objective if q.stages else "No objectives."
    return True, f"Quest accepted: '{q.title}'\nObjective: {stage_desc}"


async def advance_quest_check(engram: str, completion_key: str) -> list[str]:
    """
    Check if any active quest has a stage matching completion_key.
    If so, advance it and return narrative messages.
    """
    messages = []
    active = await db.list_active_quests(engram)
    for entry in active:
        qid = entry["quest_id"]
        stage_n = entry["stage"]
        q = QUEST_REGISTRY.get(qid)
        if q is None:
            continue
        stage = q.stage(stage_n)
        if stage and stage.completion_key == completion_key:
            new_stage = stage_n + 1
            await db.advance_quest(engram, qid, new_stage)
            if q.is_complete(new_stage):
                messages.append(f"  [QUEST COMPLETE] '{q.title}'!")
                messages.append(f"  Reward: U{q.reward_unicreds} — collect from {q.giver_npc_id}.")
            else:
                next_stage = q.stage(new_stage)
                messages.append(f"  [QUEST UPDATE] '{q.title}'")
                messages.append(f"  Next: {next_stage.objective if next_stage else 'Return to quest giver.'}")
    return messages


async def collect_reward(engram: str, quest_id: str, char) -> tuple[bool, str]:
    """Called when player returns to NPC to collect. char is a Character instance."""
    q = QUEST_REGISTRY.get(quest_id)
    if q is None:
        return False, "Unknown quest."
    stage = await db.get_quest_stage(engram, quest_id)
    if stage is None:
        return False, "Quest not active."
    if not q.is_complete(stage):
        current_obj = q.stage(stage)
        return False, f"Quest not finished. Current objective: {current_obj.objective if current_obj else '?'}"

    char.unicreds += q.reward_unicreds
    char.dev_pts += q.reward_dev_pts
    import items as items_mod
    for iid in q.reward_item_ids:
        item = items_mod.clone(iid)
        if item:
            char.add_item(item)

    # Remove from active
    await db.advance_quest(engram, quest_id, 9999)  # sentinel for "done"

    # Faction rep rewards
    rep_msgs = []
    for faction, delta in q.faction_rewards.items():
        new_rep = char.change_rep(faction, delta)
        label = char.REP_LABELS.get(new_rep, "")
        sign = "+" if delta > 0 else ""
        rep_msgs.append(f"  [{faction.capitalize()} rep {sign}{delta}] → {label} ({new_rep:+d})")

    # Auto-unlock linked quests
    unlock_msgs = []
    for next_qid in q.unlocks_quest_ids:
        next_q = QUEST_REGISTRY.get(next_qid)
        if next_q:
            unlock_msgs.append(f"  [NEW MISSION] '{next_q.title}' is now available — speak to {next_q.giver_npc_id}.")

    return True, (
        f"Quest '{q.title}' complete!\n"
        f"  +U{q.reward_unicreds} unicreds"
        + (f"\n  +{q.reward_dev_pts} DevPts" if q.reward_dev_pts else "")
        + (f"\n  Items: {', '.join((items_mod.get(iid).name if items_mod.get(iid) else iid) for iid in q.reward_item_ids)}" if q.reward_item_ids else "")
        + ("\n" + "\n".join(rep_msgs) if rep_msgs else "")
        + ("\n" + "\n".join(unlock_msgs) if unlock_msgs else "")
    )


async def list_active(engram: str) -> list[str]:
    active = await db.list_active_quests(engram)
    lines = []
    for entry in active:
        if entry["stage"] >= 9999:
            continue
        q = QUEST_REGISTRY.get(entry["quest_id"])
        if not q:
            continue
        stage = q.stage(entry["stage"])
        campaign_tag = f"[{q.campaign_id}] " if q.campaign_id else ""
        lines.append(f"  {campaign_tag}[{q.title}] Stage {entry['stage']+1}/{len(q.stages)}: {stage.objective if stage else 'Return to giver.'}")
    return lines or ["  No active quests."]


async def list_campaign_progress(engram: str) -> list[str]:
    """Show all campaigns and which quest the player is on (or completed)."""
    lines = []
    active_map: dict[str, int] = {}
    for entry in await db.list_active_quests(engram):
        active_map[entry["quest_id"]] = entry["stage"]

    for cid, campaign in CAMPAIGN_REGISTRY.items():
        lines.append(f"\n  === {campaign.title} ===")
        lines.append(f"  {campaign.description}")
        # Walk the chain from entry quest
        qid = campaign.entry_quest_id
        seen = set()
        while qid and qid not in seen:
            seen.add(qid)
            q = QUEST_REGISTRY.get(qid)
            if not q:
                break
            stage = active_map.get(qid)
            if stage is None:
                status = "  Locked"
            elif stage >= 9999:
                status = "  Complete"
            else:
                status = f"  In Progress (stage {stage+1}/{len(q.stages)})"
            lines.append(f"    • {q.title}: {status}")
            qid = q.unlocks_quest_ids[0] if q.unlocks_quest_ids else None
    return lines if lines else ["  No campaigns found."]
