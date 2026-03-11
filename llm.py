"""Claude API wrapper for NPC dialogue."""

from __future__ import annotations
import asyncio
import config

try:
    import anthropic
    _client = anthropic.AsyncAnthropic(api_key=config.ANTHROPIC_API_KEY)
    LLM_AVAILABLE = bool(config.ANTHROPIC_API_KEY)
except Exception:
    _client = None
    LLM_AVAILABLE = False


async def npc_reply(
    npc_persona: str,
    npc_name: str,
    player_engram: str,
    player_message: str,
    history: list[dict],
    reputation: int = 0,
    world_context: str = "",
    quest_hooks: str = "",
) -> str:
    """
    Generate an NPC reply using Claude.
    history: list of {"role": "user"|"assistant", "content": str}
    Returns the NPC's reply string.
    """
    if not LLM_AVAILABLE or _client is None:
        return _fallback_reply(npc_name, player_message, reputation)

    system = f"""{npc_persona}

WORLD CONTEXT: {world_context or "It is night in Rook City, 2150. Neon lights flicker. The OmniNet hums."}
YOUR NAME: {npc_name}
PLAYER ENGRAM: {player_engram}
PLAYER REPUTATION WITH YOU: {_rep_label(reputation)}

{f"POSSIBLE QUEST HOOKS TO DROP NATURALLY: {quest_hooks}" if quest_hooks else ""}

RULES:
- Stay in character at all times. You are {npc_name}, not an AI.
- Use Neon Skies jargon freely: engrams, hashes, syncing, diving, nocturning, boosters, unicreds, grafts, etc.
- Keep replies SHORT — 1 to 3 sentences max. This is a MUD, not a novel.
- Never describe your own actions (no asterisks/emotes). Speak only dialogue.
- If reputation is Hostile, be cold, terse, or threatening. If Friendly, be warmer.
- If you have quest hooks and the moment feels right, drop a hint. Don't force it.
- Do NOT offer mechanical game commands or explain rules.
"""

    messages = list(history[-config.NPC_MEMORY_SIZE:])
    messages.append({"role": "user", "content": player_message})

    try:
        response = await asyncio.wait_for(
            _client.messages.create(
                model=config.LLM_MODEL,
                max_tokens=config.LLM_MAX_TOKENS,
                system=system,
                messages=messages,
            ),
            timeout=12.0,
        )
        return response.content[0].text.strip()
    except asyncio.TimeoutError:
        return f"{npc_name} glances at you briefly but says nothing."
    except Exception as e:
        if config.DEBUG:
            return f"[LLM ERROR: {e}]"
        return f"{npc_name} nods noncommittally."


def _rep_label(rep: int) -> str:
    if rep >= 5:   return "Trusted ally"
    if rep >= 2:   return "Friendly"
    if rep >= 0:   return "Neutral"
    if rep >= -3:  return "Suspicious"
    return "Hostile"


def _fallback_reply(npc_name: str, message: str, reputation: int) -> str:
    """Simple canned responses when LLM is unavailable."""
    if reputation < -3:
        return f"{npc_name} narrows their eyes. 'You've got nerve showing up here.'"
    if "job" in message.lower() or "work" in message.lower():
        return f"{npc_name} shrugs. 'Check the boards. Level one, underNet. That's all I'll say.'"
    if "help" in message.lower():
        return f"{npc_name} says, 'Everyone needs help in Rook City. Question is what it'll cost you.'"
    return f"{npc_name} looks you over. 'You nocturning? You look like a nocturner.'"


async def summarise_history(history: list[dict], npc_name: str) -> str:
    """Compress a long conversation history into a brief summary."""
    if not LLM_AVAILABLE or _client is None or len(history) < 6:
        return ""
    text = "\n".join(f"{m['role']}: {m['content']}" for m in history[-20:])
    try:
        response = await asyncio.wait_for(
            _client.messages.create(
                model=config.LLM_MODEL,
                max_tokens=120,
                system=f"You are summarising a conversation between {npc_name} and a player in a cyberpunk MUD. Be very brief.",
                messages=[{"role": "user", "content": f"Summarise this conversation in 2 sentences:\n{text}"}],
            ),
            timeout=8.0,
        )
        return response.content[0].text.strip()
    except Exception:
        return ""
