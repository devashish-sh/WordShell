"""Tests for WordShell fresh terminal window launcher and CLI window flags."""

from __future__ import annotations

from pathlib import Path

from rich.console import Console

from wordshell import cli
from wordshell.launcher import (
    IN_WINDOW_ENV,
    build_terminal_command,
    has_gui_display,
    is_in_spawned_window,
    launch_in_new_terminal,
)


def test_build_terminal_command_for_kitty_and_others() -> None:
    target = ["python3", "-m", "wordshell", "--inline"]

    kitty_cmd = build_terminal_command(
        target,
        title="WordShell",
        which_fn=lambda name: "/usr/bin/kitty" if name == "kitty" else None,
        env={},
    )
    assert kitty_cmd == [
        "/usr/bin/kitty",
        "--title",
        "WordShell",
        "--class",
        "wordshell",
        "python3",
        "-m",
        "wordshell",
        "--inline",
    ]

    alacritty_cmd = build_terminal_command(
        target,
        title="WordShell",
        which_fn=lambda name: "/usr/bin/alacritty" if name == "alacritty" else None,
        env={},
    )
    assert alacritty_cmd == [
        "/usr/bin/alacritty",
        "--title",
        "WordShell",
        "-e",
        "python3",
        "-m",
        "wordshell",
        "--inline",
    ]

    gnome_cmd = build_terminal_command(
        target,
        title="WordShell",
        preferred_terminal="gnome-terminal",
        which_fn=lambda name: f"/usr/bin/{name}",
        env={},
    )
    assert gnome_cmd == [
        "/usr/bin/gnome-terminal",
        "--title=WordShell",
        "--",
        "python3",
        "-m",
        "wordshell",
        "--inline",
    ]

    assert build_terminal_command(target, which_fn=lambda _n: None, env={}) is None


def test_display_detection_and_recursion_guard() -> None:
    assert has_gui_display({"WAYLAND_DISPLAY": "wayland-1"}) is True
    assert has_gui_display({"DISPLAY": ":0"}) is True
    assert has_gui_display({}) is False

    assert is_in_spawned_window({IN_WINDOW_ENV: "1"}) is True
    assert is_in_spawned_window({}) is False

    # Recursion guard blocks launching a second window when already inside one.
    assert (
        launch_in_new_terminal(
            ["wordshell", "--inline"],
            env={"WAYLAND_DISPLAY": "wayland-1", IN_WINDOW_ENV: "1"},
        )
        is False
    )


def test_cli_new_window_spawns_and_inline_runs_locally(
    tmp_path: Path,
    monkeypatch,
) -> None:
    data_dir = tmp_path / "win_data"
    captured: list[list[str]] = []

    def _fake_launch(target_cmd: list[str], *, title: str = "WordShell", **_kwargs) -> bool:
        captured.append(target_cmd)
        return True

    monkeypatch.setattr(cli, "launch_in_new_terminal", _fake_launch)
    monkeypatch.delenv(IN_WINDOW_ENV, raising=False)

    rc = cli.run_cli(["--data-dir", str(data_dir), "--new-window"], console=Console(record=True))
    assert rc == 0
    assert len(captured) == 1
    assert "--inline" in captured[0]
    assert str(data_dir) in captured[0]

    # With --inline, it runs in the current terminal and does NOT spawn a new window.
    captured.clear()
    c_inline = Console(record=True, width=90)
    rc2 = cli.run_cli(
        ["--data-dir", str(data_dir), "--inline"],
        console=c_inline,
        input_fn=lambda _p: "exit",
    )
    assert rc2 == 0
    assert captured == []
    assert "WordShell v1.0.0" in c_inline.export_text()
