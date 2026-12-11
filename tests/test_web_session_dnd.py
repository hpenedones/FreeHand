"""Browser E2E tests for sidebar session drag-and-drop and its drop popover menu."""
from __future__ import annotations

import json
import time

import pytest

from browser_ui import click
from freehand import control, session
import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


def _seed_session(client, title: str) -> str:
    sid = wb.create(client)
    d = session.sessions_dir() / sid
    (d / "messages.json").write_text(json.dumps([{"time": time.time(), "text": f"hello {title}"}]), encoding="utf-8")
    status, data = client.request(f"/api/sessions/{sid}/title", {"title": title})
    assert status == 200, data
    return sid


def _drag_and_drop(page, source_id: str, target_id: str, *, drop: bool = True) -> dict:
    """Dispatch HTML5 drag events from session row *source_id* onto *target_id*."""
    return page.eval(f"""(() => {{
        const src = document.querySelector('#sessions .row[data-session-id="{source_id}"]');
        const dst = document.querySelector('#sessions .row[data-session-id="{target_id}"]');
        if (!src || !dst) return {{ found: false }};
        const dt = new DataTransfer();
        src.dispatchEvent(new DragEvent('dragstart', {{ bubbles: true, cancelable: true, dataTransfer: dt }}));
        const dragging = src.classList.contains('dragging');
        const over = new DragEvent('dragover', {{ bubbles: true, cancelable: true, dataTransfer: dt }});
        dst.dispatchEvent(over);
        const highlighted = dst.classList.contains('drop-target');
        const allowed = over.defaultPrevented;
        if ({'true' if drop else 'false'}) {{
            dst.dispatchEvent(new DragEvent('drop', {{ bubbles: true, cancelable: true, dataTransfer: dt }}));
        }} else {{
            dst.dispatchEvent(new DragEvent('dragleave', {{ bubbles: true, cancelable: true, dataTransfer: dt }}));
        }}
        const afterLeave = dst.classList.contains('drop-target');
        src.dispatchEvent(new DragEvent('dragend', {{ bubbles: true, cancelable: true, dataTransfer: dt }}));
        return {{
            found: true,
            dragging,
            highlighted,
            allowed,
            afterLeave,
            afterEnd: dst.classList.contains('drop-target') || src.classList.contains('dragging'),
        }};
    }})()""")


@pytest.fixture()
def three_sessions(client, chrome_page):
    a = _seed_session(client, "Session Alpha")
    b = _seed_session(client, "Session Beta")
    c = _seed_session(client, "Session Gamma")
    start(chrome_page, client, a)
    chrome_page.set_viewport(1440, 900)
    chrome_page.wait_for(
        f"Boolean(document.querySelector('#sessions .row[data-session-id=\"{a}\"]')"
        f" && document.querySelector('#sessions .row[data-session-id=\"{b}\"]')"
        f" && document.querySelector('#sessions .row[data-session-id=\"{c}\"]'))"
    )
    yield chrome_page, (a, b, c)
    assert not chrome_page.exceptions


def test_session_rows_draggable_and_highlight_guards(three_sessions):
    page, (a, b, _c) = three_sessions
    assert page.eval(f"document.querySelector('#sessions .row[data-session-id=\"{a}\"]').draggable") is True
    assert page.eval(f"document.querySelector('#sessions .row[data-session-id=\"{b}\"]').draggable") is True

    # Dragging A over B highlights B and clears cleanly on dragleave/dragend.
    hover = _drag_and_drop(page, a, b, drop=False)
    assert hover == {
        "found": True,
        "dragging": True,
        "highlighted": True,
        "allowed": True,
        "afterLeave": False,
        "afterEnd": False,
    }
    assert page.eval("!document.querySelector('.session-drop-pop')")

    # Dragging A onto itself does not highlight or open a popover.
    self_drop = _drag_and_drop(page, a, a, drop=True)
    assert self_drop["found"] is True
    assert self_drop["highlighted"] is False
    assert self_drop["allowed"] is False
    assert page.eval("!document.querySelector('.session-drop-pop')")


def test_drop_make_child_and_descendant_guard(client, three_sessions):
    page, (a, b, _c) = three_sessions

    res = _drag_and_drop(page, a, b, drop=True)
    assert res["highlighted"] is True
    assert res["afterEnd"] is False
    page.wait_for("Boolean(document.querySelector('.session-drop-pop'))")

    labels = page.eval("[...document.querySelectorAll('.session-drop-pop [role=menuitem]')].map(el => el.textContent)")
    assert labels == [
        "Make child of Session Beta",
        "Coordinate with Session Alpha",
        "Review Session Alpha's changes",
    ]

    click(page, ".session-drop-pop .drop-action-child")
    page.wait_for("!document.querySelector('.session-drop-pop')")
    page.wait_for(
        f"Boolean(document.querySelector('#sessions .child-list .row.child[data-session-id=\"{a}\"]'))"
    )
    info_a = session.info(session.sessions_dir() / a)
    assert info_a.get("parent_id") == b

    # Dragging B onto its own child A disables "Make child of Session Alpha" to prevent cycles.
    _drag_and_drop(page, b, a, drop=True)
    page.wait_for("Boolean(document.querySelector('.session-drop-pop'))")
    assert page.eval("document.querySelector('.session-drop-pop .drop-action-child').disabled") is True
    assert page.eval("document.querySelector('.session-drop-pop .drop-action-coordinate').disabled") is False
    assert page.eval("document.querySelector('.session-drop-pop .drop-action-review').disabled") is False
    assert session.info(session.sessions_dir() / b).get("parent_id") is None


def test_drop_coordinate_opens_target_and_fills_composer(three_sessions):
    page, (a, b, _c) = three_sessions

    _drag_and_drop(page, a, b, drop=True)
    page.wait_for("Boolean(document.querySelector('.session-drop-pop'))")
    click(page, ".session-drop-pop .drop-action-coordinate")

    page.wait_for(f"view.session === {json.dumps(b)} && input.value.includes({json.dumps(a)})")
    prompt = page.eval("input.value")
    assert a in prompt
    assert "Session Alpha" in prompt
    assert page.eval("document.activeElement === input") is True


def test_drop_review_calls_api_and_opens_review_session(three_sessions, monkeypatch):
    page, (a, b, _c) = three_sessions
    sent = []

    def fake_send(self, text, mode="queue", images=None, files=None):
        sent.append((self.dir.name, text))
        return {"queued": True}

    monkeypatch.setattr(control.Controller, "send", fake_send)

    _drag_and_drop(page, a, b, drop=True)
    page.wait_for("Boolean(document.querySelector('.session-drop-pop'))")
    click(page, ".session-drop-pop .drop-action-review")

    page.wait_for(f"view.session !== {json.dumps(a)} && view.session !== {json.dumps(b)} && Boolean(view.session)")
    review_sid = page.eval("view.session")
    assert len(sent) == 1
    assert sent[0][0] == review_sid
    assert a in sent[0][1]
    assert "Session Alpha" in sent[0][1]
    assert session.info(session.sessions_dir() / review_sid).get("kind") == "review"


def test_normal_click_and_contextmenu_untouched(three_sessions):
    page, (a, b, _c) = three_sessions

    # Normal click still switches sessions.
    click(page, f'#sessions .row[data-session-id="{b}"]')
    page.wait_for(f"view.session === {json.dumps(b)}")

    # Right-click still opens the normal session context menu (not the drop popover).
    page.eval(
        f"document.querySelector('#sessions .row[data-session-id=\"{a}\"]')"
        ".dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))"
    )
    page.wait_for("Boolean(document.querySelector('.pop:not(.session-drop-pop)'))")
    items = page.eval("[...document.querySelectorAll('.pop [role=menuitem]')].map(el => el.textContent)")
    assert "Rename" in items
    assert "Copy session ID" in items
