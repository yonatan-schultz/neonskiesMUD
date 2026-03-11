"""ANSI colour helpers for terminal MUD output."""

RESET   = "\033[0m"
BOLD    = "\033[1m"
DIM     = "\033[2m"

# Foreground colours
BLACK   = "\033[30m"
RED     = "\033[31m"
GREEN   = "\033[32m"
YELLOW  = "\033[33m"
BLUE    = "\033[34m"
MAGENTA = "\033[35m"
CYAN    = "\033[36m"
WHITE   = "\033[37m"

# Bright foreground
BRED    = "\033[91m"
BGREEN  = "\033[92m"
BYELLOW = "\033[93m"
BBLUE   = "\033[94m"
BMAGENTA= "\033[95m"
BCYAN   = "\033[96m"
BWHITE  = "\033[97m"

def c(text: str, *codes: str) -> str:
    return "".join(codes) + text + RESET

def room_name(text: str) -> str:
    return c(text, BOLD, BMAGENTA)

def room_desc(text: str) -> str:
    return c(text, WHITE)

def exits_line(text: str) -> str:
    return c(text, DIM, CYAN)

def npc_name(text: str) -> str:
    return c(text, BOLD, BYELLOW)

def player_name(text: str) -> str:
    return c(text, BOLD, BCYAN)

def error(text: str) -> str:
    return c(text, BRED)

def success(text: str) -> str:
    return c(text, BGREEN)

def warning(text: str) -> str:
    return c(text, BYELLOW)

def info(text: str) -> str:
    return c(text, CYAN)

def highlight(text: str) -> str:
    return c(text, BOLD, BWHITE)

def damage(text: str) -> str:
    return c(text, BRED)

def heal(text: str) -> str:
    return c(text, BGREEN)

def omni(text: str) -> str:
    return c(text, BOLD, BBLUE)

def separator(width: int = 60) -> str:
    return c("─" * width, DIM, MAGENTA)

def header(text: str) -> str:
    pad = max(0, (60 - len(text)) // 2)
    return c(" " * pad + text, BOLD, BMAGENTA)

def stat_bar(label: str, current: int, maximum: int, colour: str = BGREEN) -> str:
    filled = "█" * current
    empty  = "░" * (maximum - current)
    return f"{c(label, BOLD)}: {c(filled, colour)}{c(empty, DIM)}"

def dice_result(rolled: list[int]) -> str:
    parts = []
    for d in rolled:
        if d == 6:
            parts.append(c(str(d), BOLD, BGREEN))
        else:
            parts.append(c(str(d), DIM))
    return "[" + " ".join(parts) + "]"