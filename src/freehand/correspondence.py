"""The messages a session exchanged with other sessions through the sessions skill, for the web interface's panel.

The skill signs every message with its sender's session ID, so the conversation between two sessions can be read
back from their journals: what came in is in this session's, what went out is in the other session's."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from . import export, session

SIGNATURE = re.compile(r"\s*\[Message from Freehand session ([^\s\].]+)\. To reply:[^\]]*\]\s*$")
SESSION_ID = re.compile(r"\b\d{8}-\d{6}-[0-9a-f]{6}\b")


def sign(text: str, sender: str) -> str:
    """*text* as the sessions skill's `child.py send` signs it, so it is labelled and listed as from *sender*."""
    return (f"{text}\n\n[Message from Freehand session {sender}. To reply: "
            f"~/.freehand/skills/sessions/child.py send {sender} \"...\"]")


def signed(text: str) -> tuple[str | None, str]:
    """The sending session's ID (None when a person wrote it) and the message without its signature."""
    m = SIGNATURE.search(text)
    return (m.group(1), text[:m.start()]) if m else (None, text)


def _peer_ids(d: Path, entries: list[dict[str, Any]], waiting: list[dict[str, Any]]) -> list[str]:
    """Senders of incoming messages, sessions named in this one's commands, and children it started."""
    found: list[str] = []
    for e in entries:
        if e["kind"] == "user":
            found.append(signed(e["text"])[0] or "")
        elif e["kind"] == "bash":
            found += SESSION_ID.findall(str(e["args"].get("command", "")))
    found += [signed(w["text"])[0] or "" for w in waiting]
    # Children are created after their parent, and session folders are named by their creation time.
    for child in sorted(p for p in d.parent.iterdir() if p.name > d.name):
        try:
            if json.loads((child / "session.json").read_text()).get("parent_id") == d.name:
                found.append(child.name)
        except (OSError, ValueError):
            continue
    return list(dict.fromkeys(p for p in found if p and p != d.name))


def _signed_users(d: Path, sender: str | None) -> list[dict[str, Any]]:
    out = []
    for e in export.timeline(d):
        if e["kind"] != "user":
            continue
        who, body = signed(e["text"])
        if who and (sender is None or who == sender):
            out.append({"from": who, "text": body.strip(), "ts": e.get("ts")})
    return out


def conversations(d: Path, waiting: list[dict[str, Any]] | None = None,
                  waiting_of: Callable[[str], list[dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
    """One entry per peer session, the most recently active first, with the messages both ways oldest first.
    `waiting` is this session's queue; `waiting_of` gives a peer's, for messages it has not read yet."""
    waiting = waiting or []
    mine = d.name
    entries = list(export.timeline(d))
    incoming = _signed_users(d, None)
    out = []
    for peer in _peer_ids(d, entries, waiting):
        pd = d.parent / peer
        if not pd.is_dir():
            continue
        messages = [{"dir": "in", "text": m["text"], "ts": m["ts"]} for m in incoming if m["from"] == peer]
        messages += [{"dir": "out", "text": m["text"], "ts": m["ts"]} for m in _signed_users(pd, mine)]
        messages.sort(key=lambda m: m["ts"] or 0)
        for w in waiting:
            who, body = signed(w["text"])
            if who == peer:
                messages.append({"dir": "in", "text": body.strip(), "waiting": True, "queue_id": w.get("id")})
        for w in (waiting_of(peer) if waiting_of else []):
            who, body = signed(w["text"])
            if who == mine:
                messages.append({"dir": "out", "text": body.strip(), "waiting": True})
        if not messages:
            continue
        title = signed(str(session.info(pd).get("title") or ""))[1].strip()
        out.append({"id": peer, "title": title, "messages": messages,
                    "last": max((m.get("ts") or 0 for m in messages), default=0)})
    return sorted(out, key=lambda c: c["last"], reverse=True)
