"""Nested child sessions: parent_id persistence, API creation, reparenting, cycle checks, and sidebar rows."""
from __future__ import annotations

from fakes import FakeResponses, say
from repl_driver import wait_until
from test_server import Client
from freehand import session


def _client(tmp_path, url):
    c = Client(tmp_path / "project")
    session.save_setting("api_base", url)
    session.set_trust(c.hub.cwd, True)
    return c


def test_session_create_and_set_parent(tmp_path, isolated_home):
    proj = tmp_path / "repo"
    proj.mkdir()
    parent = session.create(proj, interactive=True)
    child = session.create(proj, interactive=True, parent_id=parent.name)
    assert session.info(child)["parent_id"] == parent.name
    session.set_parent(child, None)
    assert session.info(child).get("parent_id") is None
    session.set_parent(child, parent.name)
    assert session.info(child)["parent_id"] == parent.name


def test_api_nested_sessions_create_reparent_and_reject_cycles(tmp_path, isolated_home):
    srv = FakeResponses([[say("ok")], [say("ok")], [say("ok")]])
    client = _client(tmp_path, srv.url)
    try:
        status, parent = client.request("/api/sessions", {})
        assert status == 200
        pid = parent["id"]

        # Reject missing parent_id
        bad_status, bad_body = client.request("/api/sessions", {"parent_id": "no-such-session"})
        assert bad_status == 400 and "Parent session not found" in bad_body["error"]

        # Create child under parent
        status, child = client.request("/api/sessions", {"parent_id": pid})
        assert status == 200
        cid = child["id"]

        # Create grandchild under child
        status, grand = client.request("/api/sessions", {"parent_id": cid})
        assert status == 200
        gid = grand["id"]

        # State exposes parent_id
        assert client.request(f"/api/sessions/{cid}")[1]["state"]["parent_id"] == pid
        assert client.request(f"/api/sessions/{gid}")[1]["state"]["parent_id"] == cid

        # Send a message in each so /api/state lists them
        for sid in (pid, cid, gid):
            seen = []
            client.events(sid, seen)
            assert client.request(f"/api/sessions/{sid}/message", {"text": "hi"})[0] == 200
            wait_until(lambda s=seen: any(e["type"] == "idle" for e in s), what=f"turn for {sid}")

        rows = {r["id"]: r for r in client.request("/api/state")[1]["sessions"]}
        assert rows[pid]["parent_id"] is None
        assert rows[cid]["parent_id"] == pid
        assert rows[gid]["parent_id"] == cid
        assert rows[pid]["project_path"] == str(client.hub.cwd)

        # Reject self-parenting and cycle (parent -> grandchild)
        assert client.request(f"/api/sessions/{pid}/parent", {"parent_id": pid})[0] == 400
        cyc_status, cyc_body = client.request(f"/api/sessions/{pid}/parent", {"parent_id": gid})
        assert cyc_status == 400 and "descendant" in cyc_body["error"]

        # Detach child from parent
        det_status, det_body = client.request(f"/api/sessions/{cid}/parent", {"parent_id": None})
        assert det_status == 200 and det_body["state"]["parent_id"] is None
        rows = {r["id"]: r for r in client.request("/api/state")[1]["sessions"]}
        assert rows[cid]["parent_id"] is None
    finally:
        client.close()
        srv.close()
