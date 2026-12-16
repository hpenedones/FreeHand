"""Git actions the person starts from the page's header and composer: the one-click action (commit, push, open a
pull request), the branch, and a worktree of its own for a new conversation. Nothing here runs for the model."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from freehand import workbench
from freehand.runtime import auth
from freehand.workbench import (WorkbenchError, filters, git, git_root, push_target, read_git, require, run,
                                status_rows)

_PRS: dict[tuple[str, str], tuple[float, dict[str, Any] | None]] = {}
_PRS_LOCK = threading.Lock()
PR_TTL = 60.0


def find_gh() -> str | None:
    """The GitHub CLI: on PATH, or where Homebrew and installers put it, which a server started from the desktop (with
    the short PATH of a graphical session) would not find by PATH alone."""
    found = shutil.which("gh")
    if found:
        return found
    for place in (Path.home() / ".local" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
        if os.access(place / "gh", os.X_OK):
            return str(place / "gh")
    return None


def web_url(remote: str) -> str | None:
    """The web page of a GitHub (or GitHub-like) remote, for its compare and pull request pages."""
    remote = remote.strip()
    found = (re.fullmatch(r"[\w.-]+@([\w.-]+):([\w./-]+?)(?:\.git)?/?", remote)
             or re.fullmatch(r"(?:https|ssh)://(?:[^@/]+@)?([\w.-]+)(?::\d+)?/([\w./-]+?)(?:\.git)?/?", remote))
    return f"https://{found.group(1)}/{found.group(2)}" if found else None


def _try(root: Path, *args: str) -> str:
    """A read the header makes by itself: nothing the repository's config names is run (workbench.read_git)."""
    try:
        # names=[]: none of the commands the header reads with converts file contents, so no filter applies
        return read_git(root, *args, names=[]).strip()
    except WorkbenchError:
        return ""


def default_branch(root: Path, remote: str) -> str:
    head = _try(root, "symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD") if remote else ""
    if head:
        return head.split("/", 1)[-1]
    branches = set(_try(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines())
    return next((b for b in ("main", "master", "trunk") if b in branches), "")


def pull_request(root: Path, branch: str) -> dict[str, Any] | None:
    """The open or last pull request of *branch*, through the GitHub CLI when it is installed and signed in. A
    minute's cache: the header asks after every turn, and `gh` asks the network."""
    gh = find_gh()
    if not branch or branch.startswith("-") or not gh:
        return None
    key = (str(root), branch)
    with _PRS_LOCK:
        cached = _PRS.get(key)
        if cached and time.monotonic() - cached[0] < PR_TTL:
            return cached[1]
    found = None
    try:
        out = run(root, [gh, "pr", "view", branch, "--json", "number,url,state,title"], timeout=8)
        data = json.loads(out)
        if isinstance(data, dict) and data.get("url"):
            found = {k: data.get(k) for k in ("number", "url", "state", "title")}
    except (WorkbenchError, ValueError):
        found = None
    with _PRS_LOCK:
        _PRS[key] = (time.monotonic(), found)
    return found


def forget_pull_request(root: Path, branch: str) -> None:
    with _PRS_LOCK:
        _PRS.pop((str(root), branch), None)


def main_worktree(root: Path) -> Path:
    first = _try(root, "worktree", "list", "--porcelain").split("\n", 1)[0]
    return Path(first[len("worktree "):]).resolve() if first.startswith("worktree ") else root


def summary(cwd: Path, pr: bool = True) -> dict[str, Any]:
    """What the header and the composer show about the repository *cwd* is in, and the one action offered."""
    try:
        root = git_root(cwd)
    except WorkbenchError:
        return {"repo": False}
    branch = _try(root, "branch", "--show-current")
    files = [r["path"] for r in status_rows(root, filters(root))]
    remotes = _try(root, "remote").splitlines()
    upstream = _try(root, "rev-parse", "--abbrev-ref", "@{upstream}")
    ahead = behind = 0
    if upstream:
        counts = _try(root, "rev-list", "--left-right", "--count", "HEAD...@{upstream}").split()
        if len(counts) == 2:
            ahead, behind = int(counts[0]), int(counts[1])
    else:
        ahead = int(_try(root, "rev-list", "--count", "HEAD") or 0) if branch else 0
    remote = upstream.split("/", 1)[0] if upstream else ("origin" if "origin" in remotes else
                                                           (remotes[0] if remotes else ""))
    base = default_branch(root, remote)
    main = main_worktree(root)
    out = {"repo": True, "root": str(root), "branch": branch, "changes": len(files), "upstream": upstream,
           "changed": files[:20],
           "ahead": ahead, "behind": behind, "remote": remote, "default": base,
           "web": web_url(_try(root, "remote", "get-url", remote)) if remote else None,
           "worktree": main != root, "main": str(main), "gh": find_gh(),
           "branches": _try(root, "for-each-ref", "--sort=-committerdate",
                            "--format=%(refname:short)", "refs/heads").splitlines(),
           "pr": pull_request(root, branch) if pr and remote and branch and branch != base else None}
    target = push_target(root, branch) if upstream else None
    out["push_to"] = (f"{target[0]}/{target[1][len('refs/heads/'):]}" if target
                      else f"{remote}/{branch}" if remote and branch and not upstream else "")
    out["quick"] = quick_action(out)
    return out


def quick_action(s: dict[str, Any]) -> dict[str, Any]:
    """The header's one button, after the state of the branch: what most people do next with it. The person still
    confirms what it does (a commit asks for its message, a push or a pull request says where it goes)."""
    def hint(label: str, why: str) -> dict[str, Any]:
        return {"label": label, "action": None, "hint": why}

    if not s.get("repo"):
        return hint("Commit", "This folder is not a Git repository.")
    if not s["branch"]:
        return hint("Commit", "Switch to a branch first (the repository is on a detached HEAD).")
    open_pr = bool(s.get("pr") and str(s["pr"].get("state", "")).upper() == "OPEN")
    on_default = s["branch"] == s.get("default")
    if s["changes"]:
        if not s["remote"] or s["behind"]:
            return {"label": "Commit", "action": "commit"}
        if open_pr or on_default:
            return {"label": "Commit & push", "action": "commit-push"}
        return {"label": "Commit, push & PR", "action": "commit-push-pr"}
    if not s["remote"]:
        return hint("Commit", "Nothing to commit, and no remote to push to.")
    if s["behind"] and s["ahead"]:
        return hint("Sync", "The branch and its upstream have diverged: pull or rebase in the terminal.")
    if s["behind"]:
        return {"label": "Pull", "action": "pull"}
    if s["ahead"]:
        if open_pr or on_default:
            return {"label": "Push", "action": "push"}
        return {"label": "Push & create PR", "action": "push-pr"}
    if open_pr:
        return {"label": "View PR", "action": "view-pr"}
    if not on_default and s.get("upstream"):
        return {"label": "Create PR", "action": "pr"}
    return hint("Up to date", "Nothing to commit or push.")


def commit_all(root: Path, message: str) -> str:
    require(isinstance(message, str) and message.strip(), "Write a commit message.")
    git(root, "add", "--all")
    return git(root, "commit", "-m", message[:10000], timeout=120)


REMOTE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}")


def remote_name(raw: Any, remotes: list[str]) -> str:
    """A remote the repository has configured, by its exact name: never an option, an empty or an unknown name."""
    require(isinstance(raw, str) and REMOTE_NAME.fullmatch(raw) and ".." not in raw, "Invalid remote name.")
    require(raw in remotes, "Choose a configured remote.")
    return raw


def _valid_branch(root: Path, name: str) -> bool:
    return bool(name) and not name.startswith("-") and _try(root, "check-ref-format", "--branch", name) == name


def push_plan(root: Path, upstream: Any = None) -> tuple[str, str, str, bool]:
    """Where a push of the current branch goes: (branch, remote, remote branch, set upstream). Read from the
    repository's state alone, so it can be shown before the person confirms and checked again right before."""
    branch = _try(root, "branch", "--show-current")
    require(branch, "Switch to a branch before pushing.")
    require(_valid_branch(root, branch), "Invalid branch name.")
    remotes = _try(root, "remote").splitlines()
    require(remotes, "Add a remote in the Git panel before pushing.")
    if upstream is not None:
        return branch, remote_name(upstream, remotes), branch, True
    if _try(root, "rev-parse", "--abbrev-ref", "@{upstream}"):
        target = push_target(root, branch)
        require(target, "Git's configuration does not name one branch this push would update. Push from a terminal.",
                409)
        return branch, remote_name(target[0], remotes), target[1][len("refs/heads/"):], False
    return branch, remote_name("origin" if "origin" in remotes else remotes[0], remotes), branch, True


def push(root: Path, upstream: Any = None, expect: Any = None) -> str:
    """Push the current branch to the one remote branch push_plan() names, as one explicit refspec after `--`: a
    remote or branch name can never be read as an option, and push.default or a remote's push refspecs cannot
    widen it. *expect* ("remote/branch", as the confirmation showed it) must still be the target, or nothing is
    pushed and the person confirms again."""
    branch, remote, into, track = push_plan(root, upstream)
    if expect is not None:
        require(isinstance(expect, str) and expect == f"{remote}/{into}",
                f"The push target changed to {remote}/{into} after you confirmed. Nothing was pushed; "
                "check the branch and remote, then push again.", 409)
    require(_valid_branch(root, into), "Invalid remote branch name.")
    # The repository's config does not choose the program run on the other side of a local or SSH remote (a
    # command-line --receive-pack wins over remote.<name>.receivepack; a -c one would not), nor an ext:: transport.
    return run(root, [*workbench.GIT, "-c", "protocol.ext.allow=never", "push", "--receive-pack=git-receive-pack",
                      *(["--set-upstream"] if track else []), "--", remote,
                      f"refs/heads/{branch}:refs/heads/{into}"], timeout=120)


def create_pr(root: Path, title: str = "", body: str = "", expect: Any = None) -> dict[str, Any]:
    """A pull request of the current branch into the default one: with the GitHub CLI when there is one, else the
    compare page in the browser, where the person writes it."""
    s = summary(root, pr=False)
    require(s["branch"] and s["branch"] != s["default"],
            f"Create a branch for this work first: pull requests go into {s['default'] or 'the default branch'}.")
    if not s["upstream"] or s["ahead"]:
        push(root, expect=expect)
    forget_pull_request(root, s["branch"])
    if s["gh"]:
        args = [s["gh"], "pr", "create", "--head", s["branch"]]
        args += ["--base", s["default"]] if s["default"] else []
        args += ["--title", title[:300], "--body", body[:20000]] if title.strip() else ["--fill"]
        out = run(root, args, timeout=120)
        url = next((w for w in reversed(out.split()) if w.startswith("https://")), "")
        return {"url": url, "output": out, "created": True}
    require(s["web"], "Install the GitHub CLI (gh), or add a GitHub remote, to open a pull request from here.")
    base, head = quote(s["default"] or "main", safe=""), quote(s["branch"], safe="")
    return {"url": f"{s['web']}/compare/{base}...{head}?expand=1", "created": False}


def branch_name(raw: Any) -> str:
    require(isinstance(raw, str) and raw.strip(), "Name the branch.")
    name = raw.strip()
    require(not name.startswith("-") and len(name) <= 200, "Invalid branch name.")
    return name


def new_worktree(project: Path, branch: str, base: str = "") -> Path:
    """A worktree of *project*'s repository on a new *branch* (from *base*, else from what is checked out), in
    ~/.freehand/worktrees/<repository>/: its own files and index, the same history."""
    root = git_root(project)
    branch = branch_name(branch)
    git(root, "check-ref-format", "--branch", branch)
    require(branch not in _try(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines(),
            f"A branch named {branch} already exists. Choose another name.", 409)
    if base:
        require(not base.startswith("-"), "Invalid base branch.")
        git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    parent = auth.home() / "worktrees" / (re.sub(r"[^A-Za-z0-9_.-]", "-", root.name) or "repository")
    parent.mkdir(parents=True, exist_ok=True)
    target = parent / (re.sub(r"[^A-Za-z0-9_.-]", "-", branch)[:60] + "-" + format(time.time_ns() % 16**6, "06x"))
    git(root, "worktree", "add", "-b", branch, str(target), *([base] if base else []), timeout=120)
    return target.resolve()


def merge_back(worktree: Path) -> dict[str, Any]:
    """Merge the branch of a linked worktree into the branch checked out in the repository's main folder. Refused,
    not half done, when the main folder has changes of its own; a merge that conflicts is aborted."""
    root = git_root(worktree)
    main = main_worktree(root)
    require(main != root, "This conversation is not in a linked worktree.")
    branch = _try(root, "branch", "--show-current")
    require(branch, "The worktree is not on a branch.")
    require(not branch.startswith("-"), "Invalid branch name.")
    require(not git(root, "status", "--porcelain=v1", "--untracked-files=no").strip(),
            "Commit the worktree's changes first: only commits are merged.", 409)
    target = _try(main, "branch", "--show-current")
    require(target, "The main folder is not on a branch.", 409)
    require(target != branch, "The main folder has this branch checked out already.", 409)
    require(not git(main, "status", "--porcelain=v1", "--untracked-files=no").strip(),
            f"The main folder ({main}) has uncommitted changes. Commit or stash them, then merge again.", 409)
    try:
        out = git(main, "merge", "--no-ff", "--no-edit", branch, timeout=120)
    except WorkbenchError as exc:
        _try(main, "merge", "--abort")
        raise WorkbenchError(f"The merge into {target} conflicts, so it was undone; nothing changed in {main}. "
                             f"Merge in a terminal to resolve it.\n\n{exc}", 409) from None
    return {"output": out, "into": target, "main": str(main), "branch": branch}


def branch_context(cwd: Path) -> tuple[str, str]:
    """Current branch name and default base branch for *cwd*, or ('', '') outside a Git repository."""
    try:
        root = git_root(cwd)
    except WorkbenchError:
        return "", ""
    branch = _try(root, "branch", "--show-current")
    remotes = _try(root, "remote").splitlines()
    upstream = _try(root, "rev-parse", "--abbrev-ref", "@{upstream}")
    remote = upstream.split("/", 1)[0] if upstream else ("origin" if "origin" in remotes else
                                                           (remotes[0] if remotes else ""))
    base = default_branch(root, remote)
    return branch, base


def _pick_merge_base(root: Path, branch: str, remote: str, base: str) -> tuple[str, str]:
    """Return (merge_base_sha, display_base_name) against the closest ancestor of *base*."""
    candidates: list[tuple[str, str]] = []
    if base:
        if branch != base and _try(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}^{{commit}}"):
            candidates.append((f"refs/heads/{base}", base))
        if remote and _try(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{base}^{{commit}}"):
            candidates.append((f"refs/remotes/{remote}/{base}", f"{remote}/{base}" if branch == base else base))
    best_mb, best_label, best_ts = "", "", -1
    for ref, label in candidates:
        mb = _try(root, "merge-base", "HEAD", ref)
        if not mb:
            continue
        ts_str = _try(root, "show", "-s", "--format=%ct", mb)
        ts = int(ts_str) if ts_str.isdigit() else 0
        if ts > best_ts:
            best_mb, best_label, best_ts = mb, label, ts
    if best_mb:
        return best_mb, best_label
    head = _try(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    return head, "HEAD"


def _untracked_diff(root: Path, rel: str, max_bytes: int = 200_000) -> tuple[dict[str, Any], str]:
    """Format an untracked file as a unified diff entry matching snapshots.diff()."""
    path = root / rel
    try:
        raw = path.read_bytes()
    except OSError:
        return {"path": rel, "status": "A", "binary": True, "added": 0, "deleted": 0}, ""
    if b"\x00" in raw[:8192] or len(raw) > max_bytes:
        patch = f"diff --git a/{rel} b/{rel}\nnew file mode 100644\nBinary files /dev/null and b/{rel} differ\n"
        return {"path": rel, "status": "A", "binary": True, "added": 0, "deleted": 0}, patch
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if not lines:
        patch = f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n--- /dev/null\n+++ b/{rel}\n"
        return {"path": rel, "status": "A", "binary": False, "added": 0, "deleted": 0}, patch
    body = "".join(f"+{line}\n" for line in lines)
    if not text.endswith("\n"):
        body += "\\ No newline at end of file\n"
    patch = (f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n"
             f"--- /dev/null\n+++ b/{rel}\n@@ -0,0 +1,{len(lines)} @@\n{body}")
    return {"path": rel, "status": "A", "binary": False, "added": len(lines), "deleted": 0}, patch


def branch_diff(cwd: Path, max_chars: int = 400_000) -> dict[str, Any]:
    """All changes on the current branch against its base branch (commits + staged + unstaged + untracked)."""
    try:
        root = git_root(cwd)
    except WorkbenchError:
        return {"scope": "branch", "off": "This folder is not a Git repository.", "files": [], "patch": "", "label": ""}
    branch = _try(root, "branch", "--show-current")
    remotes = _try(root, "remote").splitlines()
    upstream = _try(root, "rev-parse", "--abbrev-ref", "@{upstream}")
    remote = upstream.split("/", 1)[0] if upstream else ("origin" if "origin" in remotes else
                                                           (remotes[0] if remotes else ""))
    base = default_branch(root, remote)
    mb, base_label = _pick_merge_base(root, branch, remote, base)
    if not mb:
        return {"scope": "branch", "branch": branch, "base": base_label or base, "branch_base": base,
                "commits": 0, "files": [], "patch": "", "cut": False, "label": ""}
    commits_str = _try(root, "rev-list", "--count", f"{mb}..HEAD")
    commits = int(commits_str) if commits_str.isdigit() else 0
    ns_raw = git(root, "diff", "--name-status", "--no-renames", "-z", mb).split("\0")
    status_map: dict[str, str] = {}
    i = 0
    while i + 1 < len(ns_raw):
        if ns_raw[i]:
            status_map[ns_raw[i + 1]] = ns_raw[i][:1]
        i += 2
    files: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in git(root, "diff", "--numstat", "--no-renames", "-z", mb).split("\0"):
        added, _, rest = row.partition("\t")
        deleted, _, rel = rest.partition("\t")
        if rel:
            seen.add(rel)
            files.append({"path": rel, "status": status_map.get(rel, "M"), "binary": added == "-",
                          "added": int(added) if added.isdigit() else 0,
                          "deleted": int(deleted) if deleted.isdigit() else 0})
    patches = [git(root, "diff", "--no-renames", "--no-color", "--no-ext-diff", "--unified=3", mb)]
    untracked = [u for u in git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if u]
    for rel in untracked:
        if rel in seen:
            continue
        entry, u_patch = _untracked_diff(root, rel)
        files.append(entry)
        if u_patch:
            patches.append(u_patch)
    patch = "".join(patches)
    cut = len(patch) > max_chars
    label = f"{branch} vs {base_label}" if branch else f"vs {base_label}"
    return {"scope": "branch", "branch": branch, "base": base_label, "branch_base": base or base_label,
            "commits": commits, "files": files, "patch": patch[:max_chars], "cut": cut, "label": label}


_PR_URL_RE = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)")
_JOURNAL_PRS: dict[str, tuple[float, list[str]]] = {}
_PR_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any] | None]] = {}
_PR_INFLIGHT: set[tuple[str, str]] = set()
_PR_CACHE_LOCK = threading.Lock()
_PR_STATE_TTL = 120.0


def _journal_pr_urls(session_dir: Path) -> list[str]:
    """GitHub PR URLs mentioned in a session's conversation (excluding injected <context> blocks)."""
    journal = session_dir / "log" / "journal.jsonl"
    try:
        st = journal.stat()
    except OSError:
        return []
    key = str(journal)
    with _PR_CACHE_LOCK:
        cached = _JOURNAL_PRS.get(key)
        if cached and cached[0] == st.st_mtime:
            return list(cached[1])
    urls: list[str] = []
    seen: set[str] = set()
    try:
        with journal.open("rb") as f:
            if st.st_size > 4_000_000:
                f.seek(st.st_size - 4_000_000)
            lines = f.read().decode("utf-8", errors="ignore").splitlines()
        for line in lines:
            if "github.com/" not in line or "/pull/" not in line:
                continue
            try:
                ev = json.loads(line)
                if isinstance(ev, dict):
                    kind = ev.get("kind")
                    if kind == "user":
                        chunk = str(ev.get("text") or "").rsplit("</context>", 1)[-1]
                    elif kind in ("assistant", "tool_result"):
                        chunk = str(ev.get("text") or ev.get("output") or "")
                    else:
                        continue
                else:
                    chunk = line
            except ValueError:
                chunk = line
            for m in _PR_URL_RE.finditer(chunk):
                url = m.group(0)
                if url not in seen:
                    seen.add(url)
                    urls.append(url)
    except OSError:
        return []
    with _PR_CACHE_LOCK:
        _JOURNAL_PRS[key] = (st.st_mtime, urls)
    return urls


def _normalize_pr(data: dict[str, Any]) -> dict[str, Any] | None:
    url = str(data.get("url") or "")
    num = data.get("number")
    if not url or not num:
        return None
    raw_state = str(data.get("state") or "OPEN").upper()
    state = "DRAFT" if raw_state == "OPEN" and data.get("isDraft") else raw_state
    m = _PR_URL_RE.search(url)
    repo = m.group(2) if m else ""
    return {"number": int(num), "url": url, "repo": repo, "title": str(data.get("title") or ""),
            "state": state, "branch": str(data.get("headRefName") or "")}


def _schedule_pr_fetch(kind: str, target: str, cwd: Path) -> None:
    gh = find_gh()
    if not gh:
        return
    cache_key = (kind, target)
    now = time.monotonic()
    with _PR_CACHE_LOCK:
        cached = _PR_CACHE.get(cache_key)
        if cached and now - cached[0] < _PR_STATE_TTL:
            return
        if cache_key in _PR_INFLIGHT:
            return
        _PR_INFLIGHT.add(cache_key)

    def worker() -> None:
        found = None
        try:
            arg = target.split("\0", 1)[1] if kind == "branch" else target
            out = run(cwd, [gh, "pr", "view", arg, "--json",
                            "number,url,state,isDraft,title,headRefName"], timeout=8)
            raw = json.loads(out)
            if isinstance(raw, dict):
                found = _normalize_pr(raw)
        except (WorkbenchError, ValueError, OSError):
            found = None
        with _PR_CACHE_LOCK:
            _PR_CACHE[cache_key] = (time.monotonic(), found)
            _PR_INFLIGHT.discard(cache_key)

    threading.Thread(target=worker, name="freehand-pr", daemon=True).start()


_REPO_META_CACHE: dict[str, tuple[float, tuple[Path | None, str, str, str | None]]] = {}
_REPO_META_TTL = 30.0


def _primary_remote(root: Path, branch: str, remotes: list[str]) -> tuple[str, str | None]:
    """Pick the best web remote for *root*: tracked remote for current/default branch, then fork, then origin."""
    if not remotes:
        return "", None
    candidates: list[str] = []
    for b in dict.fromkeys(b for b in (branch, "main", "master") if b):
        tracked = _try(root, "config", "--get", f"branch.{b}.remote")
        if tracked in remotes:
            candidates.append(tracked)
    for preferred in ("fork", "origin"):
        if preferred in remotes:
            candidates.append(preferred)
    candidates.extend(remotes)
    for name in dict.fromkeys(candidates):
        url = web_url(_try(root, "remote", "get-url", name))
        if url:
            return name, url
    return "", None


def _repo_meta(cwd: Path | None) -> tuple[Path | None, str, str, str | None]:
    """Cached (root, branch, default_base, web_url) for a Git repo with a web remote."""
    if not cwd or not cwd.is_dir():
        return None, "", "", None
    key = str(cwd)
    now = time.monotonic()
    with _PR_CACHE_LOCK:
        cached = _REPO_META_CACHE.get(key)
        if cached and now - cached[0] < _REPO_META_TTL:
            return cached[1]
    result: tuple[Path | None, str, str, str | None] = (None, "", "", None)
    try:
        root = git_root(cwd)
    except WorkbenchError:
        root = None
    if root is not None:
        remotes = _try(root, "remote").splitlines()
        cur_branch = _try(root, "branch", "--show-current")
        remote, url = _primary_remote(root, cur_branch, remotes)
        if remote and url:
            result = (root, cur_branch, default_branch(root, remote), url)
    with _PR_CACHE_LOCK:
        _REPO_META_CACHE[key] = (now, result)
    return result


def _github_repo(cwd: Path | None) -> tuple[Path | None, str, str]:
    """Return (root, branch, default_base) if *cwd* is a Git repo with a web remote, else (None, '', '')."""
    root, branch, base, _url = _repo_meta(cwd)
    return root, branch, base


def repo_url(cwd: Path | None) -> str | None:
    """Cached web URL (e.g. https://github.com/org/repo) for *cwd*'s primary git remote, if any."""
    return _repo_meta(cwd)[3]


def session_prs(session_dir: Path, cwd: Path | None, branch: str = "", *, fetch: bool = True) -> list[dict[str, Any]]:
    """Cached PRs for a session (current branch + journal PR URLs). Never blocks on network I/O."""
    root, cur_branch, base = _github_repo(cwd)
    active_branch = cur_branch or branch
    urls = _journal_pr_urls(session_dir)
    if not root and not urls:
        return []
    branch_key = f"{root}\0{active_branch}" if root and active_branch and active_branch != base else ""
    if fetch:
        if branch_key and root:
            _schedule_pr_fetch("branch", branch_key, root)
        fetch_cwd = root or (cwd if cwd and cwd.is_dir() else Path.home())
        for u in urls[-6:]:
            _schedule_pr_fetch("url", u, fetch_cwd)
    by_url: dict[str, dict[str, Any]] = {}
    with _PR_CACHE_LOCK:
        cur_pr = _PR_CACHE.get(("branch", branch_key), (0.0, None))[1] if branch_key else None
        if cur_pr:
            by_url[cur_pr["url"]] = {**cur_pr, "current": True}
        for u in urls:
            info = _PR_CACHE.get(("url", u), (0.0, None))[1]
            if info and info["url"] not in by_url:
                by_url[info["url"]] = {**info, "current": bool(active_branch and info.get("branch") == active_branch)}
    if not by_url:
        return []
    prs = list(by_url.values())
    has_active = any(p["state"] in ("OPEN", "DRAFT") for p in prs)
    # If the session moved to a new branch with no PR yet (or has an open PR), earlier merged PRs are superseded.
    moved_on = bool(branch_key and not cur_pr)
    for p in prs:
        p["superseded"] = p["state"] == "MERGED" and (has_active or (moved_on and not p["current"]))
    # Strip order: dimmed/older merged or closed first (left), active open/draft last (right).
    rank = lambda p: (1 if p["state"] in ("OPEN", "DRAFT") else 0, 1 if p["current"] else 0, p["number"])
    prs.sort(key=rank)
    return prs


def cleanup_worktree(session_dir: Path, *, force: bool = False) -> dict[str, Any]:
    """Remove a session's managed git worktree and delete its branch; never touches the main checkout."""
    info_path = session_dir / "session.json"
    info = json.loads(info_path.read_text(encoding="utf-8"))
    wt_meta = info.get("worktree")
    require(isinstance(wt_meta, dict) and info.get("cwd") and info.get("project"),
            "This session does not have a worktree to clean up.", 409)
    target = Path(str(info["cwd"])).resolve()
    managed_root = (auth.home() / "worktrees").resolve()
    require(managed_root in target.parents, "Refusing to remove a folder outside Freehand's worktrees.", 409)
    project = Path(str(info["project"])).resolve()
    branch = str(wt_meta.get("branch") or "")
    root = git_root(project)
    removed_worktree = False
    if target.exists():
        args = ["worktree", "remove", *(("--force",) if force else ()), "--", str(target)]
        git(root, *args)
        removed_worktree = True
    _try(root, "worktree", "prune")
    deleted_branch = ""
    if branch:
        remotes = _try(root, "remote").splitlines()
        remote = "origin" if "origin" in remotes else (remotes[0] if remotes else "")
        base = default_branch(root, remote)
        if branch != base and _try(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"):
            try:
                git(root, "branch", "-D", "--", branch)
                deleted_branch = branch
            except WorkbenchError:
                pass
    info.pop("worktree", None)
    info["worktree_cleaned"] = True
    info["cwd"] = str(project)
    tmp = info_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    tmp.replace(info_path)
    return {"removed_worktree": removed_worktree, "deleted_branch": deleted_branch}
