"""Launch WordShell's interactive REPL in a fresh standalone terminal window.

When the spawned terminal's command (`python -m wordshell --inline ...`) exits
via `exit`, `quit`, or `Ctrl+D`, the terminal emulator closes automatically.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping

IN_WINDOW_ENV = "WORDSHELL_IN_WINDOW"
PREFERRED_TERMINAL_ENV = "WORDSHELL_TERMINAL"

# Ordered list of common Linux terminal emulators to auto-detect.
_DEFAULT_TERMINALS: tuple[str, ...] = (
    "kitty",
    "alacritty",
    "ghostty",
    "wezterm",
    "foot",
    "konsole",
    "gnome-terminal",
    "xfce4-terminal",
    "xterm",
    "x-terminal-emulator",
)


def has_gui_display(env: Mapping[str, str] | None = None) -> bool:
    """Return True when a Wayland or X11 GUI display is available."""
    source = os.environ if env is None else env
    return bool(source.get("WAYLAND_DISPLAY") or source.get("DISPLAY"))


def is_in_spawned_window(env: Mapping[str, str] | None = None) -> bool:
    """Guard against recursive window spawning."""
    source = os.environ if env is None else env
    return source.get(IN_WINDOW_ENV) == "1"


def _format_terminal_invocation(
    binary_name: str,
    executable_path: str,
    target_cmd: list[str],
    title: str,
) -> list[str]:
    """Build emulator-specific CLI arguments so the window closes on exit."""
    name = binary_name.lower()
    if name == "kitty":
        return [executable_path, "--title", title, "--class", "wordshell", *target_cmd]
    if name == "alacritty":
        return [executable_path, "--title", title, "-e", *target_cmd]
    if name == "ghostty":
        return [executable_path, f"--title={title}", "-e", *target_cmd]
    if name == "wezterm":
        return [executable_path, "start", "--", *target_cmd]
    if name == "foot":
        return [executable_path, "--title", title, *target_cmd]
    if name == "konsole":
        return [executable_path, "-p", f"tabtitle={title}", "-e", *target_cmd]
    if name == "gnome-terminal":
        return [executable_path, f"--title={title}", "--", *target_cmd]
    if name == "xfce4-terminal":
        return [executable_path, f"--title={title}", "-x", *target_cmd]
    if name == "xterm":
        return [executable_path, "-T", title, "-e", *target_cmd]
    return [executable_path, "-e", *target_cmd]


def build_terminal_command(
    target_cmd: list[str],
    *,
    title: str = "WordShell",
    preferred_terminal: str | None = None,
    which_fn=shutil.which,
    env: Mapping[str, str] | None = None,
) -> list[str] | None:
    """Resolve an installed terminal emulator command for running `target_cmd`."""
    source = os.environ if env is None else env
    candidates: list[str] = []
    for override in (
        preferred_terminal,
        source.get(PREFERRED_TERMINAL_ENV),
        source.get("TERMINAL"),
    ):
        if override and override.strip():
            clean = os.path.basename(override.strip())
            if clean not in candidates:
                candidates.append(clean)
    for term in _DEFAULT_TERMINALS:
        if term not in candidates:
            candidates.append(term)

    for candidate in candidates:
        resolved = which_fn(candidate)
        if resolved:
            return _format_terminal_invocation(candidate, resolved, target_cmd, title)
    return None


def launch_in_new_terminal(
    target_cmd: list[str],
    *,
    title: str = "WordShell",
    preferred_terminal: str | None = None,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Spawn a detached fresh terminal running `target_cmd`; return True on launch."""
    source = dict(os.environ if env is None else env)
    if is_in_spawned_window(source) or not has_gui_display(source):
        return False

    cmd = build_terminal_command(
        target_cmd,
        title=title,
        preferred_terminal=preferred_terminal,
        env=source,
    )
    if cmd is None:
        return False

    child_env = dict(source)
    child_env[IN_WINDOW_ENV] = "1"

    try:
        subprocess.Popen(
            cmd,
            env=child_env,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except OSError:
        return False
