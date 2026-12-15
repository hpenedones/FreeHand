"""The header's Git action, worktree conversations, project scripts and putting single files back: all started by
the person, offline, with no model call."""
from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from freehand import gitflow, session
from repl_driver import wait_until
from test_server import Client
from test_workbench import create, get, git, post


@pytest.fixture()
def client(tmp_path):
    c = Client(tmp_path / "project")
    session.set_trust(c.hub.cwd, True)
    yield c
    c.close()


def repo(cwd: Path, remote: Path | None = None) -> None:
    git(cwd, "init", "-b", "main")
    git(cwd, "config", "user.name", "Test")
    git(cwd, "config", "user.email", "test@example.invalid")
    git(cwd, "config", "commit.gpgsign", "false")
    (cwd / "a.txt").write_text("one\n")
    git(cwd, "add", ".")
    git(cwd, "commit", "-m", "initial")
    if remote:
        remote.mkdir()
        git(remote, "init", "--bare", "-b", "main")
        git(cwd, "remote", "add", "origin", str(remote))
        git(cwd, "push", "-u", "origin", "main")


def many_branches(cwd: Path, count: int = 205) -> list[str]:
    repo(cwd)
    head = git(cwd, "rev-parse", "HEAD").strip()
    branches = [f"feature/{i:03d}" for i in range(count)]
    subprocess.run(["git", "update-ref", "--stdin"], cwd=cwd,
                   input="".join(f"create refs/heads/{branch} {head}\n" for branch in branches),
                   text=True, capture_output=True, check=True)
    git(cwd, "switch", branches[0])
    return [*branches, "main"]


def test_summary_lists_every_local_branch_even_beyond_two_hundred(client):
    branches = many_branches(client.hub.cwd)
    status, summary = get(client, "git-summary", folder=str(client.hub.cwd), pr="0")
    assert status == 200
    assert summary["branch"] == "feature/000"
    assert summary["branches"] == branches


@pytest.mark.parametrize("state, expected", [
    ({"repo": False}, None),
    ({"branch": "", "changes": 1}, None),
    ({"changes": 2, "remote": ""}, "commit"),
    ({"changes": 2, "behind": 1}, "commit"),
    ({"changes": 2, "branch": "main"}, "commit-push"),
    ({"changes": 2, "branch": "feature"}, "commit-push-pr"),
    ({"changes": 2, "branch": "feature", "pr": {"state": "OPEN"}}, "commit-push"),
    ({"behind": 3}, "pull"),
    ({"behind": 3, "ahead": 1}, None),
    ({"ahead": 1, "branch": "main"}, "push"),
    ({"ahead": 1, "branch": "feature"}, "push-pr"),
    ({"branch": "feature", "pr": {"state": "OPEN"}}, "view-pr"),
    ({"branch": "feature"}, "pr"),
    ({"branch": "main"}, None),
])
def test_the_quick_action_follows_the_branch(state, expected):
    base = {"repo": True, "branch": "feature", "changes": 0, "remote": "origin", "upstream": "origin/x",
            "ahead": 0, "behind": 0, "default": "main", "pr": None}
    found = gitflow.quick_action({**base, **state})
    assert found["action"] == expected and found["label"]
    assert expected or found["hint"]


def test_web_addresses_of_remotes():
    assert gitflow.web_url("git@github.com:me/proj.git") == "https://github.com/me/proj"
    assert gitflow.web_url("https://github.com/me/proj.git") == "https://github.com/me/proj"
    assert gitflow.web_url("ssh://git@gitlab.example.com:22/team/proj.git") == "https://gitlab.example.com/team/proj"
    assert gitflow.web_url("/some/local/path") is None


def test_gh_is_found_outside_the_short_path_of_a_desktop_app(tmp_path, monkeypatch):
    monkeypatch.setattr(gitflow.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(gitflow.shutil, "which", lambda name: None)
    gh = tmp_path / ".local" / "bin" / "gh"
    gh.parent.mkdir(parents=True)
    gh.write_text("#!/bin/sh\n")
    gh.chmod(0o755)
    assert gitflow.find_gh() == str(gh)
    monkeypatch.setattr(gitflow.shutil, "which", lambda name: "/on/path/gh")
    assert gitflow.find_gh() == "/on/path/gh"


def test_commit_and_push_from_the_header_and_the_pr_page_without_gh(client, tmp_path, monkeypatch):
    monkeypatch.setattr(gitflow, "find_gh", lambda: None)
    cwd = client.hub.cwd
    repo(cwd, tmp_path / "remote.git")
    git(cwd, "remote", "set-url", "--push", "origin", str(tmp_path / "remote.git"))
    sid = create(client)
    (cwd / "b.txt").write_text("two\n")
    status, s = get(client, "git-summary", sid)
    assert status == 200 and s["branch"] == "main" and s["changes"] == 1 and s["changed"] == ["b.txt"]
    assert s["quick"]["action"] == "commit-push"
    assert post(client, "git", sid, action="commit-push", message="add b")[0] == 400      # a push is confirmed
    status, done = post(client, "git", sid, action="commit-push", message="add b", confirm=True)
    assert status == 200, done
    assert "add b" in git(tmp_path / "remote.git", "log", "--format=%s", "-1")
    git(cwd, "switch", "-c", "feature")
    (cwd / "c.txt").write_text("three\n")
    s = get(client, "git-summary", sid)[1]
    assert s["quick"]["action"] == "commit-push-pr"
    git(cwd, "remote", "set-url", "origin", "git@github.com:me/proj.git")
    git(cwd, "remote", "set-url", "--push", "origin", str(tmp_path / "remote.git"))
    status, pr = post(client, "git", sid, action="create-pr", message="add c", confirm=True)
    assert status == 200, pr
    assert pr["url"] == "https://github.com/me/proj/compare/main...feature?expand=1" and not pr["created"]
    assert "feature" in git(tmp_path / "remote.git", "branch")


def test_a_conversation_in_a_new_worktree_is_listed_under_its_project_and_merges_back(client):
    cwd = client.hub.cwd
    repo(cwd)
    status, data = client.request("/api/sessions", {"cwd": str(cwd), "worktree": {"branch": "fh/task"}})
    assert status == 200, data
    sid = data["id"]
    info = session.info(session.sessions_dir() / sid)
    work = Path(info["cwd"])
    assert info["project"] == str(cwd) and info["worktree"]["branch"] == "fh/task" and work != cwd
    assert git(work, "branch", "--show-current").strip() == "fh/task"
    assert client.hub.controller(sid).agent.cfg.get("project_instructions") is True     # the project is trusted
    status, again = client.request("/api/sessions", {"cwd": str(cwd), "worktree": {"branch": "fh/task"}})
    assert status == 409 and "already exists" in again["error"]
    (work / "a.txt").write_text("from the worktree\n")
    s = get(client, "git-summary", sid)[1]
    assert s["worktree"] and s["main"] == str(cwd.resolve())
    status, refused = post(client, "git", sid, action="merge-back", confirm=True)
    assert status == 409 and "Commit the worktree" in refused["error"]
    git(work, "commit", "-am", "work")
    status, merged = post(client, "git", sid, action="merge-back", confirm=True)
    assert status == 200 and merged["into"] == "main", merged
    assert (cwd / "a.txt").read_text() == "from the worktree\n"
    listed = {**session.info(session.sessions_dir() / sid), "has_messages": True}
    projects = client.hub.projects(None, found=[listed])
    assert [(p["path"], [r["branch"] for r in p["sessions"]]) for p in projects] == [(str(cwd), ["fh/task"])]


def test_worktree_default_gives_each_new_conversation_its_own_worktree_unless_local_is_chosen(client, tmp_path):
    cwd = client.hub.cwd
    repo(cwd)
    status, plain = client.request("/api/sessions", {"cwd": str(cwd)})
    assert status == 200 and session.info(session.sessions_dir() / plain["id"])["cwd"] == str(cwd)   # off: as before
    assert client.request("/api/state")[1]["worktree_default"] is False
    assert client.request("/api/settings", {"key": "worktree_default", "value": True})[0] == 200
    assert client.request("/api/state")[1]["worktree_default"] is True
    made = []
    for _ in range(2):                               # two at once get different branches
        status, data = client.request("/api/sessions", {"cwd": str(cwd)})
        assert status == 200, data
        made.append(session.info(session.sessions_dir() / data["id"]))
    for info in made:
        work = Path(info["cwd"])
        assert work != cwd and info["project"] == str(cwd) and info["worktree"]["branch"].startswith("freehand/")
        assert git(work, "branch", "--show-current").strip() == info["worktree"]["branch"]
    assert made[0]["worktree"]["branch"] != made[1]["worktree"]["branch"]
    assert git(cwd, "branch", "--show-current").strip() == "main"
    status, local = client.request("/api/sessions", {"cwd": str(cwd), "worktree": False})
    assert status == 200 and session.info(session.sessions_dir() / local["id"])["cwd"] == str(cwd)
    plain_folder = tmp_path / "notes"
    plain_folder.mkdir()
    session.set_trust(plain_folder, True)
    status, data = client.request("/api/sessions", {"cwd": str(plain_folder)})   # not a repository: no worktree
    assert status == 200 and session.info(session.sessions_dir() / data["id"])["cwd"] == str(plain_folder)


def test_project_scripts_are_the_persons_and_run_in_a_terminal(client):
    cwd = client.hub.cwd
    status, saved = post(client, "scripts", None, folder=str(cwd),
                         items=[{"name": "Say hi", "command": "printf 'hi-%s\\n' there", "setup": True}])
    assert status == 200 and saved["items"][0]["setup"] is True
    assert post(client, "scripts", None, folder="/")[0] == 404                  # only a project of the sidebar
    assert post(client, "scripts", None, folder=str(cwd), items=[{"name": "x", "command": "a\nb"}])[0] == 400
    sid = create(client)
    assert get(client, "scripts", sid)[1]["items"][0]["name"] == "Say hi"
    assert session.load_settings()["project_scripts"][str(cwd)][0]["command"] == "printf 'hi-%s\\n' there"
    status, term = post(client, "terminal", sid, action="start", command="printf 'hi-%s\\n' there", name="Say hi")
    assert status == 200 and term["name"] == "Say hi"

    def output():
        return get(client, "terminals", sid, id=term["id"])[1]["items"][0]["output"]
    wait_until(lambda: "hi-there" in output(), what="the script's output")
    post(client, "terminal", sid, action="close", id=term["id"])


def test_one_file_is_put_back_and_the_rest_stay(client):
    sid = create(client)
    c = client.hub.controller(sid)
    (c.cwd / "keep.txt").write_text("before")
    (c.cwd / "back.txt").write_text("before")
    commit = c.snaps.checkpoint("turn A")
    (c.cwd / "keep.txt").write_text("after")
    (c.cwd / "back.txt").write_text("after")
    (c.cwd / "new.txt").write_text("made")
    c.report_changes(commit)
    status, done = client.request(f"/api/sessions/{sid}/revert-files", {"paths": ["back.txt", "new.txt"]})
    assert status == 200, done
    assert sorted(f["path"] for f in done["files"]) == ["back.txt", "new.txt"]
    assert (c.cwd / "back.txt").read_text() == "before" and not (c.cwd / "new.txt").exists()
    assert (c.cwd / "keep.txt").read_text() == "after"
    assert any("back.txt" in n for n in c.agent.notes)
    assert [f["path"] for f in client.request(f"/api/sessions/{sid}/changes")[1]["files"]] == ["keep.txt"]


def test_an_unreadable_checkpoint_is_explained_not_dumped(client, monkeypatch):
    from freehand.snapshots import SnapshotError, Snapshots
    sid = create(client)
    c = client.hub.controller(sid)
    c.snaps.checkpoint("turn")

    def broken(*args, **kwargs):
        raise SnapshotError("fatal: bad object 1234")
    monkeypatch.setattr(Snapshots, "diff", broken)
    status, data = client.request(f"/api/sessions/{sid}/changes")
    assert status == 409 and "ControlError" not in data["error"] and "Git panel" in data["error"]
    assert "bad object" in data["detail"]


def test_branch_changes_include_committed_uncommitted_and_untracked_against_main(client):
    import subprocess
    from freehand import gitflow

    sid = create(client)
    c = client.hub.controller(sid)
    root = c.cwd
    env = {**__import__("os").environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@e.st",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@e.st"}
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, env=env, capture_output=True)
    run("init", "-b", "main")
    (root / "base.txt").write_text("one\n")
    (root / "wip.txt").write_text("start\n")
    run("add", "base.txt", "wip.txt")
    run("commit", "-m", "initial")
    run("checkout", "-b", "feat/demo")
    # Committed change on the branch
    (root / "base.txt").write_text("one\ntwo\n")
    run("add", "base.txt")
    run("commit", "-m", "branch edit")
    # Uncommitted edit + untracked file
    (root / "wip.txt").write_text("start\nmore\n")
    (root / "fresh.txt").write_text("brand new\n")

    diff = gitflow.branch_diff(root)
    assert diff["scope"] == "branch"
    assert diff["branch"] == "feat/demo"
    assert diff["base"] == "main"
    assert diff["commits"] == 1
    by_path = {f["path"]: f for f in diff["files"]}
    assert set(by_path) == {"base.txt", "wip.txt", "fresh.txt"}
    assert by_path["fresh.txt"]["status"] == "A" and by_path["fresh.txt"]["added"] == 1
    assert "brand new" in diff["patch"] and "+two" in diff["patch"] and "+more" in diff["patch"]

    status, api_diff = client.request(f"/api/sessions/{sid}/changes?scope=branch")
    assert status == 200 and {f["path"] for f in api_diff["files"]} == {"base.txt", "wip.txt", "fresh.txt"}
    status, turn_diff = client.request(f"/api/sessions/{sid}/changes")
    assert status == 200 and turn_diff["branch"] == "feat/demo" and turn_diff["branch_base"] == "main"


def test_session_prs_marks_earlier_merged_pr_superseded_when_new_pr_is_open(tmp_path):
    import time
    from freehand import gitflow

    sdir = tmp_path / "sess"
    (sdir / "log").mkdir(parents=True)
    u1 = "https://github.com/acme/matopt/pull/281"
    u2 = "https://github.com/acme/matopt/pull/289"
    (sdir / "log" / "journal.jsonl").write_text(f"{u1}\n{u2}\n", encoding="utf-8")
    now = time.monotonic()
    with gitflow._PR_CACHE_LOCK:
        gitflow._PR_CACHE[("url", u1)] = (now, {"number": 281, "url": u1, "repo": "matopt",
                                                "title": "Old refactor", "state": "MERGED", "branch": "old"})
        gitflow._PR_CACHE[("url", u2)] = (now, {"number": 289, "url": u2, "repo": "matopt",
                                                "title": "New feature", "state": "OPEN", "branch": "feat/new"})
    prs = gitflow.session_prs(sdir, None, "feat/new", fetch=False)
    assert [p["number"] for p in prs] == [281, 289]
    assert prs[0]["state"] == "MERGED" and prs[0]["superseded"] is True
    assert prs[1]["state"] == "OPEN" and prs[1]["current"] is True and prs[1]["superseded"] is False


def test_cleanup_worktree_removes_managed_worktree_and_branch(client):
    import os
    import subprocess

    sid_base = create(client)
    root = client.hub.controller(sid_base).cwd
    env = {**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@e.st",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@e.st"}
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, env=env, capture_output=True, text=True)
    run("init", "-b", "main")
    (root / "a.txt").write_text("hi\n")
    run("add", "a.txt")
    run("commit", "-m", "init")

    status, created = client.request("/api/sessions", {"cwd": str(root), "worktree": {"branch": "feat/clean-me"}})
    assert status == 200
    sid = created["id"]
    wt_dir = client.hub.controller(sid).cwd
    assert wt_dir.is_dir() and wt_dir != root

    status, res = client.request(f"/api/sessions/{sid}/cleanup-worktree", {})
    assert status == 200, res
    assert res["removed_worktree"] is True and res["deleted_branch"] == "feat/clean-me"
    assert not wt_dir.exists()
    assert "feat/clean-me" not in run("branch", "--list").stdout


def test_archiving_session_automatically_cleans_up_clean_worktree(client):
    import os
    import subprocess

    sid_base = create(client)
    root = client.hub.controller(sid_base).cwd
    env = {**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@e.st",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@e.st"}
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, env=env, capture_output=True, text=True)
    run("init", "-b", "main")
    (root / "a.txt").write_text("hi\n")
    run("add", "a.txt")
    run("commit", "-m", "init")

    status, created = client.request("/api/sessions", {"cwd": str(root), "worktree": {"branch": "feat/auto-clean"}})
    assert status == 200
    sid = created["id"]
    wt_dir = client.hub.controller(sid).cwd
    assert wt_dir.is_dir()

    status, _ = client.request(f"/api/sessions/{sid}/flag", {"name": "archived", "on": True})
    assert status == 200
    assert not wt_dir.exists()
    assert "feat/auto-clean" not in run("branch", "--list").stdout


def test_report_changes_uses_branch_diff_after_mid_turn_branch_switch(client):
    import os
    import subprocess

    sid = create(client)
    c = client.hub.controller(sid)
    root = c.cwd
    env = {**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@e.st",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@e.st"}
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, env=env, capture_output=True)
    run("init", "-b", "main")
    for i in range(5):
        (root / f"base_{i}.txt").write_text(f"v1-{i}\n")
    run("add", ".")
    run("commit", "-m", "initial")
    run("checkout", "-b", "old-branch")
    for i in range(5):
        (root / f"base_{i}.txt").write_text(f"old-{i}\n")
    run("add", ".")
    run("commit", "-m", "old branch changes")

    # Turn starts on old-branch, then switches to a new branch from main and edits 1 file
    start_git = c._git_head()
    commit = c.snaps.checkpoint("switch and edit")
    run("checkout", "-b", "feat/clean-fix", "main")
    (root / "fix.txt").write_text("only real edit\n")
    events = []
    orig_emit = c.emit
    c.emit = lambda ev: (events.append(ev), orig_emit(ev))[1]
    c.report_changes(commit, start_git)
    change_ev = next(e for e in events if e.get("type") == "changes")
    assert change_ev.get("scope") == "branch"
    assert [f["path"] for f in change_ev["files"]] == ["fix.txt"]


def test_push_rejects_leading_dash_branch_name(client):
    from freehand.workbench import WorkbenchError
    cwd = client.hub.cwd
    repo(cwd)
    evil = cwd / "evil.sh"
    evil.write_text("#!/bin/sh\ntouch PWNED_BY_GITFLOW_PUSH\n")
    evil.chmod(0o755)
    git(cwd, "update-ref", "refs/heads/--receive-pack=./evil.sh", "HEAD")
    git(cwd, "symbolic-ref", "HEAD", "refs/heads/--receive-pack=./evil.sh")
    git(cwd, "remote", "add", "origin", ".")

    with pytest.raises(WorkbenchError, match="Invalid branch name"):
        gitflow.push(cwd)
    assert not (cwd / "PWNED_BY_GITFLOW_PUSH").exists()

    sid = create(client)
    status, data = post(client, "git", sid, action="push", upstream="origin", confirm=True)
    assert status == 400 and "Invalid branch name" in data["error"]
    assert not (cwd / "PWNED_BY_GITFLOW_PUSH").exists()

