"""Incognito sessions leave no trace under HERMES_HOME.

A real ``tui_gateway`` subprocess (the process the TUI, the classic CLI and Desktop drive) runs a
turn against the recording fake provider in a session created with ``incognito: true``. The turn
types a unique marker and runs a terminal tool. After the session closes and the gateway exits,
no file anywhere under HERMES_HOME (state.db and its WAL, logs, memories, audit hooks' output)
may contain the marker, the session must not be listed or resumable, the memory tool must not be
offered, and the terminal child must see ``HERMES_SESSION_INCOGNITO=1`` so hooks and skill
scripts can skip their own logging.

The control case runs the same turn in an ordinary session and requires the marker to be found,
so the scan itself is proven able to see a persisted transcript.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from tests.e2e.core.history._helpers import (
    NO_BACKGROUND_REVIEW,
    OFFLINE_CONFIG,
    GatewayError,
    Script,
    Spawned,
    TuiGateway,
    child_env,
    run_oneshot,
)
from tests.fakes.fake_llm_provider import FakeLLMServer, Text, ToolCall, write_hermes_home


@pytest.fixture
def world(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    hermes_home = Path(os.environ["HERMES_HOME"])  # hermetic per-test tmp dir from the conftest
    workdir = tmp_path / "work"
    workdir.mkdir()
    script = Script()
    spawned = Spawned()
    with FakeLLMServer(script) as srv:
        write_hermes_home(hermes_home, srv.base_url, extra_config=OFFLINE_CONFIG + NO_BACKGROUND_REVIEW)
        yield {"srv": srv, "script": script, "home": home, "hermes_home": hermes_home,
               "workdir": workdir, "spawned": spawned}
        leaked = spawned.reap()
        assert not leaked, f"subprocesses outlived the test: {leaked}"


_WINDOWS_ENV = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PROGRAMDATA",
                "PROGRAMFILES", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")


def _gateway_env(world: dict) -> dict[str, str]:
    env = child_env(world["home"], world["hermes_home"], world["workdir"])
    if os.name == "nt":  # the shared allowlist is POSIX-shaped; Windows needs its profile dirs
        home = world["home"]
        env.update({k: os.environ[k] for k in _WINDOWS_ENV if k in os.environ})
        env.update(USERPROFILE=str(home), APPDATA=str(home / "AppData" / "Roaming"),
                   LOCALAPPDATA=str(home / "AppData" / "Local"), TEMP=str(home), TMP=str(home))
    return env


def _files_containing(root: Path, needle: bytes) -> list[str]:
    hits = []
    for path in root.rglob("*"):
        if path.is_file():
            try:
                if needle in path.read_bytes():
                    hits.append(str(path.relative_to(root)))
            except OSError:
                continue
    return sorted(hits)


def _run_turn(world: dict, *, incognito: bool) -> tuple[str, str, str]:
    """One turn with a terminal tool call; returns (marker, live sid, stored sid)."""
    script = world["script"]
    marker = f"incog-marker-{uuid.uuid4().hex[:12]}"
    script.actions.append(ToolCall("terminal", {"command": f"echo {marker}-tool INCOG=$HERMES_SESSION_INCOGNITO"}))
    script.actions.append(Text(f"{marker}-answer"))
    env = _gateway_env(world)
    with TuiGateway(env, world["workdir"], world["spawned"]) as gw:
        params = {"cwd": str(world["workdir"])}
        if incognito:
            params["incognito"] = True
        res = gw.call("session.create", params)
        sid, stored = res["session_id"], res["stored_session_id"]
        if incognito:
            assert (res.get("info") or {}).get("incognito") is True, res.get("info")
        done = gw.submit(sid, f"{marker} please run the tool")
        assert done.get("status") != "error", done
        listed = gw.call("session.list", {"limit": 50, "include_hidden": True})
        listed_ids = {row.get("id") for row in listed.get("sessions") or []}
        assert (stored in listed_ids) is (not incognito), (incognito, stored, listed_ids)
        gw.call("session.close", {"session_id": sid})
        if incognito:
            try:
                resumed = gw.call("session.resume", {"session_id": stored}, timeout=30)
            except GatewayError:
                resumed = None
            assert resumed is None, f"a closed incognito session was resumable: {resumed}"
    assert not script.actions, f"scripted responses never consumed: {script.actions}"
    return marker, sid, stored


def test_incognito_session_leaves_no_trace(world):
    srv, hermes_home = world["srv"], world["hermes_home"]
    marker, _sid, _stored = _run_turn(world, incognito=True)

    main = srv.main_requests()
    assert main, "the turn never reached the model"
    tool_names = {t["function"]["name"] for t in main[0].get("tools") or []}
    assert "memory" not in tool_names, f"memory tool offered in incognito: {sorted(tool_names)}"
    tool_results = [m for m in main[-1]["messages"] if m.get("role") == "tool"]
    assert tool_results and "INCOG=1" in str(tool_results[-1].get("content")), (
        f"terminal child did not see HERMES_SESSION_INCOGNITO=1: {tool_results[-1:]}")

    hits = _files_containing(hermes_home, marker.encode())
    assert not hits, f"incognito marker persisted under HERMES_HOME in: {hits}"


def _stop_owner(world: dict) -> None:
    env = _gateway_env(world)
    subprocess.run([sys.executable, "-m", "hermes_cli.main", "gateway", "stop"], cwd=str(world["workdir"]),
                   env={**env, "PWD": str(world["workdir"])}, stdin=subprocess.DEVNULL,
                   capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)


def test_cli_incognito_session_is_deleted_when_it_ends(world):
    """``hermes chat -q ... --incognito`` runs on the always-on session owner, which keeps a row while the
    session is open and deletes it, transcript and all, when its last viewer (this CLI) leaves."""
    srv, script, hermes_home = world["srv"], world["script"], world["hermes_home"]
    marker = f"incog-marker-{uuid.uuid4().hex[:12]}"
    script.actions.append(ToolCall("terminal", {"command": f"echo {marker}-tool INCOG=$HERMES_SESSION_INCOGNITO"}))
    script.actions.append(Text(f"{marker}-answer"))
    env = {**_gateway_env(world), "HERMES_INCOGNITO": "1"}
    try:
        out, _sid = run_oneshot(env, world["workdir"], f"{marker} please run the tool", world["spawned"])
        assert f"{marker}-answer" in out, out[-2000:]
        main = srv.main_requests()
        tool_names = {t["function"]["name"] for t in main[0].get("tools") or []}
        assert "memory" not in tool_names, f"memory tool offered in incognito: {sorted(tool_names)}"
        tool_results = [m for m in main[-1]["messages"] if m.get("role") == "tool"]
        assert tool_results and "INCOG=1" in str(tool_results[-1].get("content")), tool_results[-1:]
        # The owner finishes the viewer close at its next idle point, off the CLI's exit path.
        deadline = time.monotonic() + 60
        while (hits := _files_containing(hermes_home, marker.encode())) and time.monotonic() < deadline:
            time.sleep(0.5)
    finally:
        _stop_owner(world)
    hits = _files_containing(hermes_home, marker.encode())
    assert not hits, f"incognito marker persisted under HERMES_HOME in: {hits}"


def test_ordinary_session_is_persisted_control(world):
    hermes_home = world["hermes_home"]
    marker, _sid, _stored = _run_turn(world, incognito=False)
    hits = _files_containing(hermes_home, marker.encode())
    assert any(h.startswith("state.db") for h in hits), f"control turn not found by the scan: {hits}"
