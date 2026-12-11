"""Real-browser tests for the Mission / Workspace Board; offline fake model only."""
from __future__ import annotations

import json
import threading

from fake_providers import FakeChat
from freehand import server, session
from repl_driver import wait_until
import test_web_e2e as e2e
import test_workbench as wb
from test_workbench import create

chrome_page = e2e.chrome_page
client = wb.client


def start(page, client, sid):
    page.navigate(server.address(client.httpd, client.hub) + "#" + sid)
    page.wait_for(f"view.session === {json.dumps(sid)} && Boolean(view.state) && Boolean(window.freehandWorkbench)")


def seed_session(client, sid, title):
    sdir = session.sessions_dir() / sid
    state_dir = sdir / ".state"
    state_dir.mkdir(exist_ok=True)
    (state_dir / "meta.json").write_text(json.dumps({"turn": 1, "status": "replied"}), encoding="utf-8")
    status, data = client.request(f"/api/sessions/{sid}/title", {"title": title})
    assert status == 200, data


def write_session_extras(sid, *, branch="", status=None, summary="", prs=None):
    sdir = session.sessions_dir() / sid
    if branch:
        sjson = sdir / "session.json"
        info = json.loads(sjson.read_text(encoding="utf-8"))
        info["worktree"] = {"branch": branch}
        sjson.write_text(json.dumps(info), encoding="utf-8")
    if status is not None or summary:
        state_dir = sdir / ".state"
        state_dir.mkdir(exist_ok=True)
        (state_dir / "workbench.json").write_text(
            json.dumps({"outcome": status or "error", "summary": summary}),
            encoding="utf-8",
        )
    if prs is not None:
        state_dir = sdir / ".state"
        state_dir.mkdir(exist_ok=True)
        (state_dir / "prs.json").write_text(json.dumps({"prs": prs}), encoding="utf-8")


def test_mission_board_create_persist_and_cards(client, chrome_page, monkeypatch):
    sid_a = create(client)
    sid_b = create(client)
    seed_session(client, sid_a, "Auth service")
    seed_session(client, sid_b, "Billing webhooks")
    write_session_extras(sid_a, branch="feat/auth", status="error", summary="Token check timed out")
    write_session_extras(sid_b, branch="feat/billing")

    monkeypatch.setattr(
        client.hub,
        "_row_prs",
        lambda s: [{"number": 42, "state": "OPEN", "title": "Add auth", "url": "https://github.com/o/r/pull/42"}]
        if s["id"] == sid_a else [],
    )

    start(chrome_page, client, sid_a)

    # Open Missions from the compact sidebar nav button alongside Activity.
    chrome_page.eval("document.querySelector('#missions').click()")
    chrome_page.wait_for("document.querySelector('.workbench[data-section=\"missions\"] .mission-new') !== null")
    assert chrome_page.eval("document.querySelector('#drawer').classList.contains('mission-board')")

    # Create a named mission; picker enforces selecting at least 2 sessions.
    chrome_page.eval("document.querySelector('.mission-new').click()")
    chrome_page.wait_for("document.querySelectorAll('.mission-pick-row input').length >= 2")
    assert chrome_page.eval("document.querySelector('.mission-save').disabled") is True

    chrome_page.eval(f"""(() => {{
      const name = document.querySelector('.mission-name-input');
      name.value = 'Release Alpha';
      name.dispatchEvent(new Event('input', {{ bubbles: true }}));
      const cbs = [...document.querySelectorAll('.mission-pick-row input')];
      cbs.find((c) => c.value === {json.dumps(sid_a)}).click();
    }})()""")
    assert chrome_page.eval("document.querySelector('.mission-save').disabled") is True

    chrome_page.eval(f"""(() => {{
      const cbs = [...document.querySelectorAll('.mission-pick-row input')];
      cbs.find((c) => c.value === {json.dumps(sid_b)}).click();
      document.querySelector('.mission-picker').requestSubmit();
    }})()""")

    chrome_page.wait_for("document.querySelectorAll('.mission-card').length === 2")
    card_a = chrome_page.eval(
        f"document.querySelector('.mission-card[data-id=\"{sid_a}\"]').textContent"
    )
    assert "Auth service" in card_a
    assert "feat/auth" in card_a
    assert "Token check timed out" in card_a
    assert chrome_page.eval(
        f"Boolean(document.querySelector('.mission-card[data-id=\"{sid_a}\"] .pr-strip'))"
    )
    assert chrome_page.eval(
        f"Boolean(document.querySelector('.mission-card[data-id=\"{sid_a}\"] .mission-resume'))"
    )

    # Clicking Open switches to that session.
    chrome_page.eval(f"document.querySelector('.mission-card[data-id=\"{sid_b}\"] .mission-open').click()")
    chrome_page.wait_for(f"view.session === {json.dumps(sid_b)}")

    # Reload and open Missions via the Activity drawer shortcut; mission persists in localStorage.
    chrome_page.navigate(server.address(client.httpd, client.hub) + "#" + sid_a)
    chrome_page.wait_for(f"view.session === {json.dumps(sid_a)} && Boolean(window.freehandWorkbench)")
    chrome_page.eval("document.querySelector('#inbox').click()")
    chrome_page.wait_for("Boolean(document.querySelector('.act-board'))")
    chrome_page.eval("document.querySelector('.act-board').click()")
    chrome_page.wait_for("document.querySelectorAll('.mission-card').length === 2")
    assert "Release Alpha" in chrome_page.eval("document.querySelector('.mission-tabs').textContent")
    assert not chrome_page.exceptions


def test_mission_board_broadcast_stop_and_coordinator(client, chrome_page, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    gate = threading.Event()
    started_slow = threading.Event()

    def responder(body):
        last = (body.get("messages") or [{}])[-1].get("content", "")
        if "HOLD_TURN" in str(last):
            started_slow.set()
            gate.wait(timeout=15)
            return {"content": "Released."}
        return {"content": "Ack."}

    srv = FakeChat([responder] * 12)
    try:
        session.save_setting("provider", "openai-chat")
        session.save_setting("model", "gpt-5.4")
        session.save_setting("api_base", srv.url)

        sid_a = create(client)
        sid_b = create(client)
        seed_session(client, sid_a, "Frontend UI")
        seed_session(client, sid_b, "Backend API")
        start(chrome_page, client, sid_a)

        # Seed a saved mission in localStorage and open the board.
        chrome_page.eval(
            f"keep('freehand.missions', {{ active: 'm-1', items: [{{ id: 'm-1', name: 'Release Beta', "
            f"sessions: [{json.dumps(sid_a)}, {json.dumps(sid_b)}] }}] }}); "
            "freehandWorkbench.open('missions');"
        )
        chrome_page.wait_for("document.querySelectorAll('.mission-card').length === 2")

        # Broadcast sends to both sessions in the mission.
        chrome_page.eval("""(() => {
          const inp = document.querySelector('.mission-input');
          inp.value = 'Run final checks';
          document.querySelector('.mission-composer').requestSubmit();
        })()""")
        wait_until(
            lambda: all(
                (session.sessions_dir() / s / "transcript.json").exists()
                and "Run final checks" in (session.sessions_dir() / s / "transcript.json").read_text(encoding="utf-8")
                and not client.hub.controller(s).busy
                for s in (sid_a, sid_b)
            ),
            what="both sessions to finish broadcast",
        )
        for sid in (sid_a, sid_b):
            raw = (session.sessions_dir() / sid / "transcript.json").read_text(encoding="utf-8")
            assert "Run final checks" in raw

        # Stop button interrupts a busy session directly from its card.
        status, _ = client.request(f"/api/sessions/{sid_a}/message", {"text": "HOLD_TURN"})
        assert status == 200
        assert started_slow.wait(timeout=10)
        chrome_page.eval("freehandWorkbench.open('missions')")
        chrome_page.wait_for(
            f"Boolean(document.querySelector('.mission-card[data-id=\"{sid_a}\"] .mission-stop'))"
        )
        chrome_page.eval(f"document.querySelector('.mission-card[data-id=\"{sid_a}\"] .mission-stop').click()")
        gate.set()
        wait_until(lambda: not client.hub.controller(sid_a).busy, what="session A to stop")

        # Resume button sends RESUME_TEXT to a failed session directly from its card.
        write_session_extras(sid_b, status="error", summary="Network dropped")
        chrome_page.eval("freehandWorkbench.open('missions')")
        chrome_page.wait_for(
            f"Boolean(document.querySelector('.mission-card[data-id=\"{sid_b}\"] .mission-resume'))"
        )
        chrome_page.eval(f"document.querySelector('.mission-card[data-id=\"{sid_b}\"] .mission-resume').click()")
        wait_until(
            lambda: "Continue from where you left off."
            in (session.sessions_dir() / sid_b / "transcript.json").read_text(encoding="utf-8")
            and not client.hub.controller(sid_b).busy,
            what="session B to resume",
        )

        # Coordinator mode launches a new Coordinator session over the mission and opens it.
        before_ids = {s["id"] for s in client.hub.listed_sessions()}
        chrome_page.eval("""(() => {
          document.querySelector('.mission-mode button[data-mode="coordinator"]').click();
          const inp = document.querySelector('.mission-input');
          inp.value = 'Coordinate release signoff';
          document.querySelector('.mission-composer').requestSubmit();
        })()""")
        wait_until(
            lambda: len({s["id"] for s in client.hub.listed_sessions()} - before_ids) == 1,
            what="coordinator session to be created",
        )
        coord_id = next(iter({s["id"] for s in client.hub.listed_sessions()} - before_ids))
        chrome_page.wait_for(f"view.session === {json.dumps(coord_id)}")
        wait_until(lambda: not client.hub.controller(coord_id).busy, what="coordinator turn to finish")
        coord_info = session.info(session.sessions_dir() / coord_id)
        assert coord_info.get("title") == "Coordinator: Release Beta"
        coord_raw = (session.sessions_dir() / coord_id / "transcript.json").read_text(encoding="utf-8")
        assert sid_a in coord_raw and sid_b in coord_raw
        assert "Coordinate release signoff" in coord_raw
        assert not chrome_page.exceptions
    finally:
        gate.set()
        srv.close()
