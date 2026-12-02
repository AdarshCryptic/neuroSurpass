"""Terminal avatar for neuroSurpass — plain ASCII, no GUI, no colour.

The avatar is a small brain / neural-network picture drawn in plain
ASCII, plus the project name and the LAB-ONLY tagline. It pops up on
the terminal at the start of ``run``, ``list`` and ``talk`` so Darsh
can see at a glance which tool is running — it is NOT a GUI popup,
it does not take over the screen, and it never types anything.

Plain ASCII only: no ANSI colour codes, no emojis, so it degrades
cleanly on any plain terminal. Every line is at most 60 characters
wide, so it fits an 80-column terminal.
"""
from __future__ import annotations

import sys

AVATAR = r"""       .-~~~-.
      /  o   o  \
     |    \_/    |   neuroSurpass
     |  (     )  |   AI Agent Security Lab
      \  \___/  /
       '-.___.-'
  o---o---o---o---o   LAB-ONLY - harmless canaries
   \  |   |   |  /
    o-o   o   o-o
"""

# The tagline is part of the avatar; tests use it to check visibility.
TAGLINE = "LAB-ONLY - harmless canaries"


def avatar_text() -> str:
    """Return the avatar banner as plain text."""
    return AVATAR


def show_avatar(file=None) -> None:
    """Print the avatar banner (stdout by default)."""
    print(AVATAR, file=file or sys.stdout, end="")


def avatar_lines() -> list[str]:
    """Avatar split into lines, for width checks."""
    return AVATAR.rstrip("\n").split("\n")
