import os

HOST = "0.0.0.0"
PORT = 4000
DB_PATH = os.path.join(os.path.dirname(__file__), "neonskies.db")
TICK_INTERVAL = 2.0          # seconds between world ticks
MAX_DICE = 10                # sling auto-success threshold
DEBUG = os.getenv("NS_DEBUG", "0") == "1"
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
LLM_MODEL = "claude-sonnet-4-6"
LLM_MAX_TOKENS = 300
NPC_MEMORY_SIZE = 12         # messages kept in NPC dialogue history
DOWNTIME_REAL_SECONDS = 7200 # 2 real hours = one in-game night
GREETING_BANNER = r"""
  _   _                    ____  _    _
 | \ | | ___  ___  _ __   / ___|| | _(_) ___  ___
 |  \| |/ _ \/ _ \| '_ \  \___ \| |/ / |/ _ \/ __|
 | |\  |  __/ (_) | | | |  ___) |   <| |  __/\__ \
 |_| \_|\___|\___/|_| |_| |____/|_|\_\_|\___||___/

       R O O K   C I T Y   //  2 1 5 0
  The OmniNet is live. The night is young.
  Nocturners wanted. Pay negotiable.
"""