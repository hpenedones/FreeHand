"""Sidebar multi-select and floating action bar in Chromium; offline fake model replies only."""
from __future__ import annotations

import json
import time

import pytest

from browser_ui import click, key
from fakes import FakeResponses, say
from freehand import control, gitflow, session
from repl_driver import wait_until
import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


def _click_row(page, sid, modifiers=0):
    selector = f'#sessions .row[data-session-id="{sid}"]'
    point = page.eval(f"""(() => {{
      const node = document.querySelector({json.dumps(selector)});
      if (!node || !node.checkVisibility()) return null;
      node.scrollIntoView({{block: 'nearest', inline: 'nearest'}});
      const r = node.getBoundingClientRect();
      return [r.x + r.width * 0.4, r.y + r.height * 0.5];
    }})()""")
    assert point, f"Session row not visible: {sid}"
    x, y = point
    page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "modifiers": modifiers})
    for kind in ("mousePressed", "mouseReleased"):
        page.call("Input.dispatchMouseEvent", {
            "type": kind, "x": x, "y": y, "button": "left", "clickCount": 1, "modifiers": modifiers,
        })


def _make_session(client, title, *, failed=False, branch=""):
    sid = wb.create(client)
    sdir = session.sessions_dir() / sid
    session.set_title(sdir, title)
    (sdir / "messages.json").write_text(json.dumps([{"n": 0, "time": time.time()}]), encoding="utf-8")
    (sdir / "log").mkdir(exist_ok=True)
    events = [{"type": "user", "n": 0, "text": f"Initial task for {title}"}]
    if failed:
        events.append({"type": "turn_end", "status": "error", "detail": "boom"})
    (sdir / "log" / "journal.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in events), encoding="utf-8",
    )
    if branch:
        meta_path = sdir / "session.json"
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        data["worktree"] = {"project": str(client.hub.cwd), "branch": branch, "base": "main"}
        session._atomic_write_json(meta_path, data)
    if failed:
        (sdir / ".state").mkdir(exist_ok=True)
        (sdir / ".state" / "workbench.json").write_text(json.dumps({"outcome": "error"}), encoding="utf-8")
    return sid


def _user_texts(sid):
    return [e["text"] for e in control.history(session.sessions_dir() / sid) if e.get("type") == "user"]


@pytest.fixture()
def fake_model():
    srv = FakeResponses([say("ok")] * 20)
    try:
        session.save_setting("api_base", srv.url)
        yield srv
    finally:
        srv.close()


def test_sidebar_multiselect_and_clear(client, chrome_page):
    sids = [_make_session(client, f"Task {i}") for i in range(4)]
    start(chrome_page, client, sids[0])
    chrome_page.set_viewport(1440, 900)
    chrome_page.wait_for("document.querySelectorAll('#sessions .row[data-session-id]').length >= 4")
    order = chrome_page.eval("[...document.querySelectorAll('#sessions .row[data-session-id]')]"
                             ".map(r => r.dataset.sessionId)")

    # Normal single-click opens the session without entering multi-select.
    _click_row(chrome_page, order[1])
    chrome_page.wait_for(f"view.session === {json.dumps(order[1])}")
    assert chrome_page.eval("$('selection-bar').hidden") is True

    # Cmd-click toggles selection without changing the open session.
    _click_row(chrome_page, order[0], modifiers=4)
    chrome_page.wait_for("!$ ('selection-bar').hidden")
    assert chrome_page.eval("view.session") == order[1]
    assert chrome_page.eval("$('selection-bar').querySelector('.sel-count').textContent") == "1 selected"

    # Cmd-clicking the same row toggles it off and hides the bar.
    _click_row(chrome_page, order[0], modifiers=4)
    chrome_page.wait_for("$('selection-bar').hidden")

    # Ctrl-click (Linux/Windows) selects row 0, then Shift-click selects contiguous range 0..2.
    chrome_page.eval(
        f"document.querySelector('#sessions .row[data-session-id=\"{order[0]}\"]')"
        ".dispatchEvent(new MouseEvent('click', {ctrlKey: true, bubbles: true, cancelable: true}))"
    )
    chrome_page.wait_for("!$('selection-bar').hidden")
    _click_row(chrome_page, order[2], modifiers=8)
    chrome_page.wait_for("view.selected.size === 3")
    assert set(chrome_page.eval("[...view.selected]")) == set(order[:3])
    assert chrome_page.eval("$('selection-bar').querySelector('.sel-count').textContent") == "3 selected"

    # Escape clears selection.
    key(chrome_page, "Escape")
    chrome_page.wait_for("$('selection-bar').hidden && view.selected.size === 0")

    # Clear button also clears selection.
    _click_row(chrome_page, order[0], modifiers=4)
    chrome_page.wait_for("!$('selection-bar').hidden")
    click(chrome_page, "#sel-clear")
    chrome_page.wait_for("$('selection-bar').hidden && view.selected.size === 0")
    assert not chrome_page.exceptions


def test_multiselect_coordinate_and_synthesize(client, chrome_page, fake_model, monkeypatch):
    s1 = _make_session(client, "Auth migration", branch="feat/auth")
    s2 = _make_session(client, "Billing API")
    monkeypatch.setattr(
        gitflow, "session_prs",
        lambda path, cwd, branch: (
            [{"number": 42, "title": "Auth PR", "state": "OPEN",
              "url": "https://github.com/org/repo/pull/42", "repo": "org/repo", "current": True}]
            if branch == "feat/auth" else []
        ),
    )
    start(chrome_page, client, s1)
    chrome_page.set_viewport(1440, 900)
    chrome_page.wait_for("document.querySelectorAll('#sessions .row[data-session-id]').length >= 2")

    # Coordinate selected sessions.
    _click_row(chrome_page, s1, modifiers=4)
    _click_row(chrome_page, s2, modifiers=4)
    chrome_page.wait_for("view.selected.size === 2")
    click(chrome_page, "#sel-coordinate")
    chrome_page.wait_for("dialog.open && Boolean(dialog.querySelector('textarea'))")
    chrome_page.eval("dialog.querySelector('textarea').focus()")
    chrome_page.call("Input.insertText", {"text": "Ship auth and billing together"})
    click(chrome_page, "dialog button.btn.ink")
    chrome_page.wait_for(f"view.session && view.session !== {json.dumps(s1)} && view.session !== {json.dumps(s2)}")
    coord_id = chrome_page.eval("view.session")
    assert chrome_page.eval("view.selected.size") == 0
    wait_until(lambda: bool(_user_texts(coord_id)))
    coord_prompt = _user_texts(coord_id)[0]
    assert "Ship auth and billing together" in coord_prompt
    assert s1 in coord_prompt and "Auth migration" in coord_prompt
    assert s2 in coord_prompt and "Billing API" in coord_prompt
    assert "feat/auth" in coord_prompt
    assert "#42" in coord_prompt and "https://github.com/org/repo/pull/42" in coord_prompt
    assert "~/.freehand/skills/sessions/child.py" in coord_prompt
    assert session.info(session.sessions_dir() / coord_id)["title"].startswith("Coordinate:")

    # Synthesize selected sessions.
    _click_row(chrome_page, s1, modifiers=4)
    _click_row(chrome_page, s2, modifiers=4)
    chrome_page.wait_for("view.selected.size === 2")
    click(chrome_page, "#sel-synthesize")
    chrome_page.wait_for(f"view.session && view.session !== {json.dumps(coord_id)}")
    synth_id = chrome_page.eval("view.session")
    assert chrome_page.eval("view.selected.size") == 0
    wait_until(lambda: bool(_user_texts(synth_id)))
    synth_prompt = _user_texts(synth_id)[0]
    assert s1 in synth_prompt and s2 in synth_prompt
    assert "~/.freehand/skills/sessions/child.py read" in synth_prompt
    assert "comparison table" in synth_prompt.lower()
    assert session.info(session.sessions_dir() / synth_id)["title"] == "Synthesize 2 sessions"
    assert not chrome_page.exceptions


def test_multiselect_broadcast_resume_and_archive(client, chrome_page, fake_model):
    s1 = _make_session(client, "Alpha")
    s2 = _make_session(client, "Beta")
    s3 = _make_session(client, "Gamma failed", failed=True)
    start(chrome_page, client, s1)
    chrome_page.set_viewport(1440, 900)
    chrome_page.wait_for("document.querySelectorAll('#sessions .row[data-session-id]').length >= 3")

    # Select 2 non-failed sessions: Resume button is hidden.
    _click_row(chrome_page, s1, modifiers=4)
    _click_row(chrome_page, s2, modifiers=4)
    chrome_page.wait_for("view.selected.size === 2")
    assert chrome_page.eval("!document.querySelector('#sel-resume')")

    # Broadcast a message to both selected sessions.
    click(chrome_page, "#sel-broadcast")
    chrome_page.wait_for("dialog.open && Boolean(dialog.querySelector('textarea'))")
    chrome_page.eval("dialog.querySelector('textarea').focus()")
    chrome_page.call("Input.insertText", {"text": "Please rebase onto main"})
    click(chrome_page, "dialog button.btn.ink")
    chrome_page.wait_for("view.selected.size === 0")
    wait_until(lambda: "Please rebase onto main" in _user_texts(s1)
               and "Please rebase onto main" in _user_texts(s2))
    assert "Please rebase onto main" not in _user_texts(s3)

    # Select one healthy + one failed session: Resume button appears and resumes only the failed one.
    _click_row(chrome_page, s1, modifiers=4)
    _click_row(chrome_page, s3, modifiers=4)
    chrome_page.wait_for("Boolean(document.querySelector('#sel-resume'))")
    assert "Resume (1)" in chrome_page.eval("document.querySelector('#sel-resume').textContent")
    before_s1 = len(_user_texts(s1))
    before_s3 = len(_user_texts(s3))
    click(chrome_page, "#sel-resume")
    chrome_page.wait_for("view.selected.size === 0")
    wait_until(lambda: len(_user_texts(s3)) == before_s3 + 1)
    assert len(_user_texts(s1)) == before_s1

    # Bulk archive + Undo.
    _click_row(chrome_page, s2, modifiers=4)
    _click_row(chrome_page, s3, modifiers=4)
    chrome_page.wait_for("view.selected.size === 2")
    click(chrome_page, "#sel-archive")
    chrome_page.wait_for(
        f"view.selected.size === 0"
        f" && !document.querySelector('#sessions .row[data-session-id=\"{s2}\"]')"
        f" && !document.querySelector('#sessions .row[data-session-id=\"{s3}\"]')"
    )
    assert session.info(session.sessions_dir() / s2).get("archived") is True
    assert session.info(session.sessions_dir() / s3).get("archived") is True

    # Undo restores both sessions.
    click(chrome_page, "#toasts button")
    chrome_page.wait_for(
        f"Boolean(document.querySelector('#sessions .row[data-session-id=\"{s2}\"]'))"
        f" && Boolean(document.querySelector('#sessions .row[data-session-id=\"{s3}\"]'))"
    )
    assert not session.info(session.sessions_dir() / s2).get("archived")
    assert not session.info(session.sessions_dir() / s3).get("archived")
    assert not chrome_page.exceptions
