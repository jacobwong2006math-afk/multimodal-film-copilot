# Multimodal Film Copilot
# Copyright (C) 2025 Multimodal Film Copilot contributors
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""Global hotkey support for `film-copilot watch`.

``pynput`` is an optional dependency, and it needs an accessible input backend
(an X/Wayland session on Linux, Accessibility permission on macOS). When it is
unavailable the loop degrades to pressing Enter in the terminal, which keeps
the command usable over SSH and inside containers.
"""

from __future__ import annotations

import sys
from collections.abc import Callable


def run_hotkey_loop(hotkey: str, on_trigger: Callable[[], None]) -> None:
    listener = _build_listener(hotkey, on_trigger)
    if listener is None:
        _run_enter_loop(on_trigger)
        return
    with listener:
        try:
            listener.join()
        except KeyboardInterrupt:
            pass


def _build_listener(hotkey: str, on_trigger: Callable[[], None]):
    try:
        from pynput import keyboard
    except Exception as exc:  # ImportError, or a backend failure at import time
        print(
            f"note: global hotkeys unavailable ({exc}).\n"
            "      Install the extra with `pip install 'film-copilot[hotkey]'`, or "
            "just press Enter below.",
            file=sys.stderr,
        )
        return None
    try:
        return keyboard.GlobalHotKeys({hotkey: on_trigger})
    except Exception as exc:
        print(f"note: could not register hotkey '{hotkey}' ({exc}).", file=sys.stderr)
        return None


def _run_enter_loop(on_trigger: Callable[[], None]) -> None:
    print("Press Enter to analyse the current VLC position, or Ctrl-C to stop.")
    while True:
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            return
        on_trigger()
