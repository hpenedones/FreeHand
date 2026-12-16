"""Real browser workbench and cross-port draft recovery; no model APIs."""
from __future__ import annotations

import json
from pathlib import Path

from freehand import server, session
from test_server import Client
import test_web_e2e as e2e
import test_workbench as wb
from test_workbench import create, git
from repl_driver import wait_until

chrome_page = e2e.chrome_page
client = wb.client


def start(page, client, sid):
    page.navigate(server.address(client.httpd, client.hub) + "#" + sid)
    page.wait_for(f"view.session === {json.dumps(sid)} && Boolean(view.state) && Boolean(window.freehandWorkbench)")


def test_workbench_panels_file_csv_git_and_safe_review(client, chrome_page):
    sid = create(client)
    cwd = client.hub.cwd
    git(cwd, "init", "-b", "main")
    (cwd / "data.csv").write_text('name,value\n"A,B","<img src=x onerror=alert(1)>"\n')
    git(cwd, "add", ".")
    git(cwd, "commit", "-m", "initial")
    (cwd / "data.csv").write_text('name,value\n"A,B","new"\n')
    start(chrome_page, client, sid)
    chrome_page.eval("freehandWorkbench.open('files')")
    chrome_page.wait_for("Boolean(document.querySelector('.file-row'))")
    assert "data.csv" in chrome_page.eval("document.querySelector('.file-tree').textContent")
    chrome_page.eval("document.querySelector('.file-name').click()")
    chrome_page.wait_for("Boolean(document.querySelector('.data-table'))")
    assert "A,B" in chrome_page.eval("document.querySelector('.data-table').textContent")
    for key in ("git", "tasks", "workspaces", "usage", "trash", "skills", "appearance", "health",
      "preview"):
        chrome_page.eval(f"freehandWorkbench.open({json.dumps(key)})")
        chrome_page.wait_for("[...document.querySelectorAll('.workbench')].some((w) => w.isConnected "
                             f"&& w.dataset.section === {json.dumps(key)})")
        assert not chrome_page.eval("Boolean(document.querySelector('.wb-error'))"), key
    chrome_page.eval("document.querySelector('#dialog').close()")                    # the settings window
    chrome_page.eval("freehandWorkbench.open('git')")
    chrome_page.eval("[...document.querySelectorAll('.git-files button')][0].click()")
    chrome_page.wait_for("document.querySelector('.git-patch')?.textContent.includes('+')")
    chrome_page.eval("void freehandWorkbench.feedback('data.csv', '2')")
    chrome_page.wait_for("document.querySelector('#dialog').open")
    chrome_page.eval("document.querySelector('#dialog input').value = 'Please keep the original header'; "
                     "document.querySelector('#dialog form').requestSubmit()")
    chrome_page.wait_for("input.value.includes('Please keep the original header')")
    assert "data.csv:2" in chrome_page.eval("input.value")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_port_change_restores_text_attachments_preferences_and_session(client, chrome_page, tmp_path):
    sid = create(client, True)
    start(chrome_page, client, sid)
    chrome_page.eval("setInput('draft across a new port'); keepDraft(); "
                     "attach([new File(['attachment contents'], 'notes.txt', {type:'text/plain'})]); "
                     "keep('freehand.sideWidth', 333)")
    chrome_page.wait_for("view.files.length === 1")
    chrome_page.eval("saveDrafts(); freehandStorage.flush()")
    assert not chrome_page.eval("freehandStorage.error")
    second = Client(tmp_path / "second-server")
    try:
        chrome_page.navigate(server.address(second.httpd, second.hub))
        chrome_page.wait_for(f"view.session === {json.dumps(sid)} && input.value === 'draft across a new port'")
        assert chrome_page.eval("view.files[0].text") == "attachment contents"
        assert chrome_page.eval("recall('freehand.sideWidth', 0)") == 333
        assert not chrome_page.exceptions
    finally:
        second.close()


def test_terminal_does_not_send_model_messages_and_appearance_survives_reload(client, chrome_page):
    sid = create(client)
    start(chrome_page, client, sid)
    # the terminal drawer under the conversation opens with a shell running in it
    chrome_page.eval("freehandWorkbench.open('terminal')")
    chrome_page.wait_for("Boolean(document.querySelector('.term-tab')) && !document.querySelector('.termdock').hidden")
    chrome_page.eval("document.querySelector('.term-input').dispatchEvent(new ClipboardEvent('paste', "
                     "{clipboardData: new DataTransfer(), bubbles:true}))")
    # Exercise the actual terminal input API and the browser's output renderer.
    wait_until(lambda: client.hub.workbench.terminals, what="a terminal")
    term = next(iter(client.hub.workbench.terminals.values()))
    term.write("printf 'browser-%s\\n' terminal\n")
    chrome_page.wait_for("document.querySelector('.terminal-screen').textContent.includes('browser-terminal')")
    # appearance is a page of the one settings window
    chrome_page.eval("freehandWorkbench.open('appearance')")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.settings select[aria-label=Language]'))")
    chrome_page.eval("(() => { const s = document.querySelector('dialog.settings select[aria-label=Language]'); "
                     "s.value='zh'; "
                     "s.dispatchEvent(new Event('change')); })()")
    assert chrome_page.eval("document.documentElement.lang") == "zh-CN"
    chrome_page.wait_for("$('settings').textContent === '设置'")
    chrome_page.eval("freehandStorage.flush()")
    chrome_page.navigate(server.address(client.httpd, client.hub))
    chrome_page.wait_for("document.documentElement.lang === 'zh-CN'")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_preview_uses_different_cookie_host_and_blocks_service_origin(client, chrome_page):
    sid = create(client)
    start(chrome_page, client, sid)
    chrome_page.eval("freehandWorkbench.open('preview')")
    # nothing opened yet: the panel says how to get a page, instead of an empty frame
    chrome_page.wait_for("Boolean(document.querySelector('.preview-stage .panel-empty'))")
    chrome_page.eval("document.querySelector('.preview-address').value='http://127.0.0.1:49199'; "
                     "document.querySelector('.preview-bar').requestSubmit()")
    assert chrome_page.eval("new URL(document.querySelector('.dev-preview').src).hostname") == "localhost"
    chrome_page.eval("document.querySelector('.preview-address').value=location.origin; "
                     "document.querySelector('.preview-bar [aria-label=\"Load again\"]').click()")
    chrome_page.wait_for("document.querySelector('.preview-problem').textContent.includes('different local')")
    assert "49199" in chrome_page.eval("document.querySelector('.dev-preview').src")
    sandbox = chrome_page.eval("document.querySelector('.dev-preview').getAttribute('sandbox')")
    assert "allow-top-navigation" not in sandbox


def test_native_and_page_search_use_the_same_switcher():
    source = (Path(server.__file__).parent / "web" / "app.js").read_text()
    native = source[source.index('desktop.onCommand((name, value)'):]
    assert 'else if (name === "find") commandPalette();' in native


def test_remapped_shortcut_replaces_default_and_handles_document_events(client, chrome_page):
    sid = create(client)
    start(chrome_page, client, sid)
    chrome_page.eval("keep('freehand.keybindings',{switcher:'Alt+9'}); "
                     "document.dispatchEvent(new KeyboardEvent('keydown',"
                     "{key:'k',code:'KeyK',metaKey:true,bubbles:true}))")
    assert not chrome_page.eval("dialog.open")
    chrome_page.eval("document.dispatchEvent(new KeyboardEvent('keydown',"
                     "{key:'9',code:'Digit9',altKey:true,bubbles:true}))")
    chrome_page.wait_for("dialog.open && Boolean(dialog.querySelector('.palette-search'))")
    assert not chrome_page.exceptions


def test_sidebar_refresh_keeps_keyboard_focus(client, chrome_page):
    from test_no_project import record
    sid = create(client)
    record(client.hub.controller(sid).dir, "Keyboard navigation", 1)
    start(chrome_page, client, sid)
    chrome_page.eval("document.querySelector('#sessions .row').focus(); drawSessions()")
    assert chrome_page.eval("document.activeElement.matches('#sessions .row')")


def test_delayed_stream_greeting_does_not_steal_workbench_focus(client, chrome_page):
    first, second = create(client), create(client)
    start(chrome_page, client, first)
    chrome_page.eval("window.originalEvents = EventSource; window.delayedStreams = []; "
                     "window.EventSource = class {constructor() {delayedStreams.push(this)} close() {}}; "
                     f"window.opening = openSession({json.dumps(second)}); void 0")
    chrome_page.wait_for("delayedStreams.length === 1")
    chrome_page.eval("document.querySelector('#inbox').focus(); "
                     "delayedStreams[0].onmessage({data:JSON.stringify({type:'hello',state:view.state})})")
    chrome_page.eval("opening")
    assert chrome_page.eval("document.activeElement.matches('#inbox')")
    chrome_page.eval("window.EventSource = originalEvents")


def test_overview_commits_shows_the_branch_and_settings_is_one_window(client, chrome_page):
    sid = create(client)
    cwd = client.hub.cwd
    git(cwd, "init", "-b", "main")
    for key, value in (("user.name", "Test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false")):
        git(cwd, "config", key, value)
    (cwd / "a.txt").write_text("1\n")
    git(cwd, "add", ".")
    git(cwd, "commit", "-m", "initial")
    (cwd / "a.txt").write_text("2\n")
    start(chrome_page, client, sid)
    # No remote: overview offers a commit with a message started from the files it touches.
    chrome_page.eval("freehandPanels.refresh({pr:false});")
    chrome_page.eval("document.querySelector('.workspace-menu').click()")
    chrome_page.wait_for("document.querySelector('.git-action')?.textContent.trim() === 'Commit'")
    assert "main" in chrome_page.eval("document.querySelector('#composer .chip.branch').textContent")
    chrome_page.eval("void document.querySelector('.git-action').click()")
    chrome_page.wait_for("document.querySelector('#dialog').open "
                         "&& document.querySelector('#dialog input')?.value === 'Update a.txt'")
    chrome_page.eval("document.querySelector('#dialog form').requestSubmit()")
    # Polling the assertion must not refresh/lock the index while the app is committing.
    wait_until(lambda: git(cwd, "--no-optional-locks", "status", "--porcelain") == "", what="the commit")
    assert git(cwd, "log", "-1", "--format=%s").strip() == "Update a.txt"
    # the side panel's tabs
    chrome_page.eval("freehandPanels.openPanel('git')")
    chrome_page.wait_for("[...document.querySelectorAll('.drawer-tabs button')].map((b) => b.textContent).join() "
                         "=== 'Changes,Files,Git,Preview,Sessions'")
    # the workbench's pages are in the settings window, and a question it asks opens over it
    chrome_page.eval("void openSettings('trash')")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.settings .workbench[data-section=trash]'))")
    tabs = chrome_page.eval("[...document.querySelectorAll('dialog.settings nav button')].map((b) => b.textContent)")
    assert {"Appearance", "Shortcuts", "Usage", "Workspaces", "Trash", "About"} <= set(tabs)
    assert "Advanced" not in tabs                     # each connection has its own Advanced settings instead
    chrome_page.eval("void confirmDialog('Sure?', 'Nothing happens.', 'Yes')")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.stacked[open]')) && $('dialog').open")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_context_settings_are_opt_in_and_save_current_or_new_defaults(client, chrome_page):
    sid = create(client)
    start(chrome_page, client, sid)
    chrome_page.eval("void openSettings('context')")
    chrome_page.wait_for("Boolean(document.querySelector('.workbench[data-section=compaction] input'))")
    # a switch, off until the person turns it on; the thresholds show with it
    enabled = "document.querySelector('.workbench[data-section=compaction] .switch')"
    assert chrome_page.eval(enabled + ".getAttribute('aria-checked')") == "false"
    assert not chrome_page.eval("document.querySelector('[aria-label=\"Start at (tokens)\"]').checkVisibility()")
    chrome_page.eval(enabled + ".click(); "
                     "document.querySelector('[aria-label=\"Start at (tokens)\"]').value = '100000'; "
                     "[...document.querySelectorAll('.workbench button')].find(b => "
                     "b.textContent === 'Save').click()")
    chrome_page.wait_for("view.state.compaction?.enabled === true")
    assert client.hub.controller(sid).agent.cfg["compaction"]["threshold_tokens"] == 100000
    chrome_page.eval("const target = document.querySelector('.workbench[data-section=compaction] select'); "
                     "target.value = 'defaults'; target.dispatchEvent(new Event('change'))")
    # the new conversations' defaults are still off: saved as they are
    chrome_page.wait_for(enabled + ".getAttribute('aria-checked') === 'false'")
    chrome_page.eval("[...document.querySelectorAll('.workbench button')].find(b => "
                     "b.textContent === 'Save').click()")
    wait_until(lambda: session.read_settings().get("compaction", {}).get("enabled") is False,
               what="compaction defaults saved")
    assert client.hub.controller(sid).agent.cfg["compaction"]["enabled"]
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_a_commit_message_being_written_survives_staging_and_goes_once_committed(client, chrome_page):
    sid = create(client)
    cwd = client.hub.cwd
    git(cwd, "init", "-b", "main")
    git(cwd, "config", "user.email", "a@b.c")
    git(cwd, "config", "user.name", "A")
    (cwd / "notes.md").write_text("one\n")
    git(cwd, "add", ".")
    git(cwd, "commit", "-m", "initial")
    (cwd / "notes.md").write_text("two\n")
    start(chrome_page, client, sid)
    chrome_page.eval("freehandWorkbench.open('git')")
    chrome_page.wait_for("Boolean(document.querySelector('.git-files input[type=checkbox]'))")
    field = "[...document.querySelectorAll('.wb-field')].find(f => f.textContent.includes('Commit message'))"
    chrome_page.eval(f"(() => {{ const i = {field}.querySelector('input, textarea'); i.value = 'Say two'; "
                     "i.dispatchEvent(new Event('input')); })()")
    chrome_page.eval("document.querySelector('.git-files input[type=checkbox]').click()")
    chrome_page.eval("[...document.querySelectorAll('.workbench button')].find(b => b.textContent === 'Stage selected')"
                     ".click()")
    wait_until(lambda: git(cwd, "diff", "--cached", "--name-only").strip() == "notes.md", what="staged")
    # the panel is drawn again around the staged file, and what was written is still there
    chrome_page.wait_for("[...document.querySelectorAll('.git-files button')].some(b => b.textContent === 'Staged')")
    assert chrome_page.eval(f"{field}.querySelector('input, textarea').value") == "Say two"
    chrome_page.eval("[...document.querySelectorAll('.workbench button')].find(b => b.textContent === 'Commit staged')"
                     ".click()")
    chrome_page.wait_for("dialog.open")
    chrome_page.eval("[...document.querySelectorAll('#dialog button')].find(b => b.textContent === 'Commit').click()")
    wait_until(lambda: git(cwd, "log", "-1", "--format=%s").strip() == "Say two", what="the commit")
    chrome_page.eval("freehandWorkbench.open('git')")
    chrome_page.wait_for("document.querySelector('.git-content')?.textContent.includes('Working tree clean')")
    (cwd / "notes.md").write_text("three\n")
    chrome_page.eval("freehandWorkbench.open('git')")
    chrome_page.wait_for(f"Boolean({field})")
    assert chrome_page.eval(f"{field}.querySelector('input, textarea').value") == ""      # committed: let go
    assert not chrome_page.exceptions


def test_files_shows_its_folder_as_steps_and_keeps_it_when_a_file_is_opened_and_closed(client, chrome_page):
    sid = create(client)
    cwd = client.hub.cwd
    (cwd / "src").mkdir()
    (cwd / "src" / "app.js").write_text("export const one = 1;\n")
    start(chrome_page, client, sid)
    chrome_page.eval("freehandPanels.openPanel('files')")
    chrome_page.wait_for("Boolean(document.querySelector('#drawer .file-row'))")
    folder = "[...document.querySelectorAll('#drawer .file-row .file-name')].find(b => b.textContent.trim() === %s)"
    chrome_page.eval(f"{folder % json.dumps('src')}.click()")
    crumbs = "[...document.querySelectorAll('#drawer .crumb')].map(c => c.textContent).join('/')"
    chrome_page.wait_for(f"{crumbs}.endsWith('/src')")
    # the list's options are in its menu, not three pop-up menus above it
    assert chrome_page.eval("document.querySelectorAll('#drawer .workbench select').length") == 0
    chrome_page.eval(f"{folder % json.dumps('app.js')}.click()")
    chrome_page.wait_for("view.drawer === 'files' && !document.querySelector('.drawer-back').hidden")
    assert chrome_page.eval("document.querySelector('.drawer-tabs').hidden")
    chrome_page.eval("document.querySelector('.drawer-back').click()")
    # back in the folder the file was opened from
    chrome_page.wait_for(f"view.drawer === 'workbench' && {crumbs}.endsWith('/src')")
    chrome_page.eval("document.querySelector('#drawer .crumb').click()")
    chrome_page.wait_for("document.querySelectorAll('#drawer .crumb').length === 1")
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def test_activity_shows_what_runs_and_reviewing_folds_cards_away_with_undo(client, chrome_page):
    import time
    from test_no_project import record

    run, bad, done = (create(client, True) for _ in range(3))
    for sid, title in ((run, "Builds the site"), (bad, "Hit a limit"), (done, "Wrote the notes")):
        record(client.hub.controller(sid).dir, title, 1)
    client.hub.controller(bad).emit({"type": "turn_end", "status": "error", "summary": "Rate limit reached"})
    client.hub.controller(done).emit({"type": "turn_end", "status": "replied", "summary": ""})
    c = client.hub.controller(run)
    c.busy, c.asked_at = True, time.time() - 75
    c.emit({"type": "tool_start", "name": "bash", "args": {"command": "\nnpm test -- --watch=false\necho done"}})
    page = chrome_page
    start(page, client, run)                           # the open one counts as seen: not one of those
    page.eval(f"unmarkSeen({bad!r}, 0); unmarkSeen({done!r}, 0); drawSessions()")
    assert page.eval("$('inbox').querySelector('.badge').textContent") == "3"
    try:
        page.eval("freehandWorkbench.open('tasks')")
        page.wait_for("Boolean(document.querySelector('.act-card'))")
        # running: what it is doing now, and for how long
        assert page.eval("[...document.querySelectorAll('.act-card')].map(c => c.dataset.id)") == [run]
        assert page.eval("document.querySelector('.act-now.cmd code').textContent") == "npm test -- --watch=false"
        assert page.eval("/^1:1\\d$/.test(document.querySelector('.act-clock').textContent)")
        assert page.eval("document.querySelector('.act-dot').classList.contains('working')")
        # stopping is a small square button named for a screen reader, there while the row is pointed at
        assert page.eval("document.querySelector('.act-stop').getAttribute('aria-label')") == "Stop"
        page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 1, "y": 1})
        page.wait_for("getComputedStyle(document.querySelector('.act-stop')).opacity === '0'")
        # a described step says what the conversation says, and keeps saying it while the model thinks after it
        c.emit({"type": "tool_start", "name": "bash", "args": {"command": "ls", "description": "List the brand icons"}})
        c.emit({"type": "tool_end", "name": "bash", "ok": True})
        c.emit({"type": "model_call"})
        page.wait_for("document.querySelector('.act-now').textContent === 'List the brand icons'")
        assert not page.eval("document.querySelector('.act-now').classList.contains('cmd')")
        counts = "Object.fromEntries([...document.querySelectorAll('.act-tabs button')].map(b => " \
                 "[b.dataset.filter, b.querySelector('.count').textContent]))"
        assert page.eval(counts) == {"running": "1", "failed": "1", "unread": "2", "all": ""}
        # failed: reviewed, the card folds away; Undo brings it back
        page.eval("document.querySelector('.act-tabs [data-filter=failed]').click()")
        page.wait_for(f"document.querySelector('.act-card')?.dataset.id === {bad!r}")
        assert page.eval("document.querySelector('.act-now.bad').textContent") == "Failed: Rate limit reached"
        page.eval("document.querySelector('.act-review').click()")
        assert page.eval("document.querySelector('.act-card').classList.contains('leaving')")
        page.wait_for("!document.querySelector('.act-card') && Boolean(document.querySelector('.act-empty'))")
        assert page.eval(counts)["failed"] == ""
        assert "Marked as reviewed" in page.eval("$('toasts').textContent")
        page.eval("[...document.querySelectorAll('#toasts button')].find(b => b.textContent === 'Undo').click()")
        page.wait_for(f"document.querySelector('.act-card:not(.leaving)')?.dataset.id === {bad!r}")
        # needs review: all at once
        page.eval("document.querySelector('.act-tabs [data-filter=unread]').click()")
        page.wait_for("document.querySelectorAll('.act-card').length === 2 && !document.querySelector('.act-all').hidden")
        page.eval("document.querySelector('.act-all').click()")
        page.wait_for("!document.querySelector('.act-card') && "
                      "document.querySelector('.act-empty h3')?.textContent === 'All caught up'")
        assert page.eval("$('inbox').querySelector('.badge').textContent") == "1"
        assert not page.exceptions
    finally:
        c.busy = False



def test_activity_resume_single_and_all_failed_sessions(chrome_page, client):
    from test_no_project import record

    one, two, ok = (create(client, True) for _ in range(3))
    for sid, title in ((one, "First failure"), (two, "Stopped midway"), (ok, "Finished fine")):
        record(client.hub.controller(sid).dir, title, 1)
    client.hub.controller(one).emit({"type": "turn_end", "status": "error", "summary": "Rate limit"})
    client.hub.controller(two).emit({"type": "turn_end", "status": "interrupted", "summary": ""})
    client.hub.controller(ok).emit({"type": "turn_end", "status": "replied", "summary": ""})
    page = chrome_page
    start(page, client, ok)
    page.eval(f"unmarkSeen({one!r}, 0); unmarkSeen({two!r}, 0); drawSessions()")
    page.eval("""(() => {
        window.__resumed = [];
        const orig = api;
        api = (path, body) => {
            if (path.endsWith('/message')) {
                window.__resumed.push([path, body.text]);
                return Promise.resolve({result: 'started'});
            }
            return orig(path, body);
        };
    })()""")
    page.eval("freehandWorkbench.open('tasks')")
    page.wait_for("Boolean(document.querySelector('.act-tabs [data-filter=failed]'))")
    page.eval("document.querySelector('.act-tabs [data-filter=failed]').click()")
    page.wait_for("document.querySelectorAll('.act-card').length === 2 "
                  "&& !document.querySelector('.act-resume-all').hidden")
    # single-session Resume button
    page.eval(f"""document.querySelector('.act-card[data-id="{one}"] .act-resume').click()""")
    page.wait_for("window.__resumed.length === 1")
    assert page.eval("window.__resumed[0]") == [f"/api/sessions/{one}/message", "Continue from where you left off."]
    # Resume all button
    page.eval("window.__resumed = []; document.querySelector('.act-resume-all').click()")
    page.wait_for("window.__resumed.length === 2")
    got = sorted(page.eval("window.__resumed"))
    assert got == sorted([
        [f"/api/sessions/{one}/message", "Continue from where you left off."],
        [f"/api/sessions/{two}/message", "Continue from where you left off."],
    ])
    assert "Resumed 2 sessions" in page.eval("$('toasts').textContent")
    assert not page.exceptions


def test_sidebar_row_and_menu_resume_failed_session(chrome_page, client):
    from test_no_project import record

    bad, ok = create(client, True), create(client, True)
    record(client.hub.controller(bad).dir, "Failed job", 1)
    record(client.hub.controller(ok).dir, "Clean job", 1)
    client.hub.controller(bad).emit({"type": "turn_end", "status": "error", "summary": "Timeout"})
    client.hub.controller(ok).emit({"type": "turn_end", "status": "replied", "summary": ""})
    page = chrome_page
    start(page, client, ok)
    page.wait_for(f"""Boolean(document.querySelector('[data-menu="session:{bad}"]'))""")
    page.eval("""(() => {
        window.__resumed = [];
        const orig = api;
        api = (path, body) => {
            if (path.endsWith('/message')) {
                window.__resumed.push([path, body.text]);
                return Promise.resolve({result: 'started'});
            }
            return orig(path, body);
        };
    })()""")
    # failed row has .row-resume and .dot.failed; clean row has neither
    assert page.eval(f"""Boolean(document.querySelector('[data-menu="session:{bad}"]')"""
                     f""".closest('.row').querySelector('.row-resume'))""")
    assert page.eval(f"""Boolean(document.querySelector('[data-menu="session:{bad}"]')"""
                     f""".closest('.row').querySelector('.dot.failed'))""")
    assert not page.eval(f"""Boolean(document.querySelector('[data-menu="session:{ok}"]')"""
                         f""".closest('.row').querySelector('.row-resume'))""")
    # clicking the inline Resume button next to the session name
    page.eval(f"""document.querySelector('[data-menu="session:{bad}"]')"""
              f""".closest('.row').querySelector('.row-resume').click()""")
    page.wait_for("window.__resumed.length === 1")
    assert page.eval("window.__resumed[0]") == [f"/api/sessions/{bad}/message", "Continue from where you left off."]
    # opening the session's ⋯ menu includes Resume at the top
    page.eval(f"""document.querySelector('[data-menu="session:{bad}"]').click()""")
    page.wait_for("Boolean(document.querySelector('.pop'))")
    items = page.eval("[...document.querySelectorAll('.pop button')].map(b => b.textContent)")
    assert items[0] == "Resume"
    page.eval("window.__resumed = []; document.querySelector('.pop button').click()")
    page.wait_for("window.__resumed.length === 1")
    assert page.eval("window.__resumed[0]") == [f"/api/sessions/{bad}/message", "Continue from where you left off."]
    assert not page.exceptions

def test_a_turn_says_what_it_is_doing():
    from freehand.control import doing

    now = doing({"type": "model_call"}, None)
    assert now == {"kind": "thinking"}
    now = doing({"type": "tool_start", "name": "bash", "args": {"command": "\n  make all\nmake test"}}, now)
    assert now == {"kind": "command", "text": "make all"}
    assert doing({"type": "tool_output"}, now) is now
    now = doing({"type": "text", "delta": "Done"}, doing({"type": "tool_end"}, now))
    assert doing({"type": "text", "delta": "."}, now) is now and now["kind"] == "writing"
    assert doing({"type": "tool_start", "name": "read_image", "args": {}}, now) == {"kind": "tool", "text": "read_image"}
    assert doing({"type": "turn_end", "status": "replied"}, now) is None
    # a described step: its description is what Activity says, and it stays while the model thinks after it,
    # as the conversation's own live line does
    step = {"type": "tool_start", "name": "bash", "args": {"command": "make", "description": "Build the site"}}
    now = doing(step, None)
    assert now == {"kind": "command", "text": "Build the site", "label": "Build the site"}
    now = doing({"type": "model_call"}, doing({"type": "tool_end"}, now))
    assert now == {"kind": "thinking", "label": "Build the site"}
    assert doing({"type": "turn_end"}, now) is None


def test_changes_panel_defaults_to_branch_diff_on_feature_branch_and_switches_to_turn(chrome_page, client):
    import os
    import subprocess

    sid = create(client, True)
    c = client.hub.controller(sid)
    root = c.cwd
    env = {**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@e.st",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@e.st"}
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, env=env, capture_output=True)
    run("init", "-b", "main")
    (root / "app.py").write_text("x = 1\n")
    run("add", "app.py")
    run("commit", "-m", "init")
    run("checkout", "-b", "feat/diff-view")
    (root / "app.py").write_text("x = 2\n")
    run("add", "app.py")
    run("commit", "-m", "update x")
    c.snaps.checkpoint("last turn")
    (root / "notes.txt").write_text("wip\n")

    page = chrome_page
    start(page, client, sid)
    page.eval("void showChanges()")
    page.wait_for("document.querySelector('.changes-scope .btn.on')?.dataset.scope === 'branch'")
    # Branch vs main shows both the committed app.py change and the uncommitted notes.txt
    files = page.eval("[...document.querySelectorAll('#drawer-body .d-file')].map(n => n.dataset.path)")
    assert set(files) == {"app.py", "notes.txt"}
    assert page.eval("!document.querySelector('.undo-these')")
    # Switching to Last turn shows only notes.txt and restores Undo these
    page.eval("document.querySelector('.changes-scope [data-scope=turn]').click()")
    page.wait_for("document.querySelector('.changes-scope .btn.on')?.dataset.scope === 'turn'")
    turn_files = page.eval("[...document.querySelectorAll('#drawer-body .d-file')].map(n => n.dataset.path)")
    assert turn_files == ["notes.txt"]
    assert page.eval("Boolean(document.querySelector('.undo-these'))")
    assert not page.exceptions


def test_sidebar_pr_icon_strip_and_popover(chrome_page, client):
    from test_no_project import record

    sid = create(client, True)
    record(client.hub.controller(sid).dir, "Orbitol integration", 1)
    page = chrome_page
    start(page, client, sid)
    page.wait_for(f"Boolean(document.querySelector('[data-menu=\"session:{sid}\"]'))")
    page.eval(f"""(() => {{
        const mockPrs = [
            {{number: 281, url: "https://github.com/acme/matopt/pull/281", repo: "matopt",
              title: "Base interface", state: "MERGED", current: false, superseded: true}},
            {{number: 289, url: "https://github.com/acme/matopt/pull/289", repo: "matopt",
              title: "Add Orbitol", state: "OPEN", current: true, superseded: false}},
        ];
        const inject = (ov) => {{
            const s = ov.projects.flatMap(p => p.sessions).find(x => x.id === {sid!r})
                || ov.no_project?.sessions?.find(x => x.id === {sid!r});
            if (s) s.prs = mockPrs;
            return ov;
        }};
        window.__mergeSent = [];
        window.__origApi = api;
        api = async (url, body) => {{
            if (url.endsWith('/message')) {{
                window.__mergeSent.push({{ url, body }});
                return {{ result: 'started' }};
            }}
            const res = await window.__origApi(url, body);
            if (url.startsWith('/api/state') && res?.projects) return inject(res);
            return res;
        }};
        loadOverview.req = (loadOverview.req || 0) + 1;
        inject(view.overview);
        drawSessions();
    }})()""")
    try:
        page.wait_for("Boolean(document.querySelector('#sessions .pr-strip'))")
        classes = page.eval("[...document.querySelectorAll('#sessions .pr-strip .pr-ico')].map(n => n.className)")
        assert classes == ["pr-ico merged dim", "pr-ico open"]
        page.eval("document.querySelector('#sessions .pr-strip').click()")
        page.wait_for("Boolean(document.querySelector('.pop.pr-pop'))")
        nums = page.eval("[...document.querySelectorAll('.pop.pr-pop .pr-pop-num')].map(n => n.textContent)")
        assert nums == ["#289", "#281"]
        badges = page.eval("[...document.querySelectorAll('.pop.pr-pop .pr-pop-badge')].map(n => n.textContent)")
        assert badges == ["Open", "Merged"]
        action_btns = page.eval(
            "[...document.querySelectorAll('.pop.pr-pop .pr-pop-line')].map(l => ["
            "l.querySelector('.pr-pop-num')?.textContent, "
            "l.querySelector('.pr-pop-review')?.textContent || null, "
            "l.querySelector('.pr-pop-merge')?.textContent || null])"
        )
        assert action_btns == [["#289", "Review", "Merge"], ["#281", None, None]]
        page.eval("document.querySelector('.pop.pr-pop .pr-pop-merge').click()")
        page.wait_for("window.__mergeSent.length === 1 && !view.sending")
        sent = page.eval("window.__mergeSent")
        assert sent[0]["url"].endswith(f"/api/sessions/{sid}/message")
        assert sent[0]["body"]["text"] == "Please merge pull request #289 (https://github.com/acme/matopt/pull/289)."
    finally:
        page.eval("api = window.__origApi; delete window.__origApi; delete window.__mergeSent;")
    assert not page.exceptions


def test_pr_popover_review_child_session_picks_different_model(chrome_page, client):
    from test_no_project import record

    sid = create(client, True)
    record(client.hub.controller(sid).dir, "Orbitol integration", 1)
    page = chrome_page
    start(page, client, sid)
    page.wait_for(f"Boolean(document.querySelector('[data-menu=\"session:{sid}\"]'))")
    page.eval(f"""(() => {{
        const mockPrs = [
            {{number: 289, url: "https://github.com/acme/matopt/pull/289", repo: "matopt",
              title: "Add Orbitol", state: "OPEN", current: true, superseded: false}},
        ];
        window.__parentModel = "gemini-2.5-pro";
        window.__reviewSent = [];
        window.__overviewLoads = 0;
        const inject = (ov) => {{
            const s = ov.projects.flatMap(p => p.sessions).find(x => x.id === {sid!r})
                || ov.no_project?.sessions?.find(x => x.id === {sid!r});
            if (s) {{
                s.prs = mockPrs;
                s.model = window.__parentModel;
                s.connection = "gemini-conn";
            }}
            return ov;
        }};
        window.__origApi = api;
        api = async (url, body) => {{
            if (url === "/api/workbench/connections") {{
                return {{
                    active: "gemini-conn",
                    items: [
                        {{ id: "gemini-conn", name: "Gemini", config: {{ provider: "openai-chat", model: "gemini-2.5-pro" }},
                           default_model: "gemini-2.5-pro", credential: {{ ready: true }}, models: ["gemini-2.5-pro"] }},
                        {{ id: "claude-conn", name: "Anthropic", config: {{ provider: "anthropic", model: "claude-opus-4-6" }},
                           default_model: "claude-opus-4-6", credential: {{ ready: true }}, models: ["claude-opus-4-6"] }},
                        {{ id: "openai-conn", name: "OpenAI", config: {{ provider: "openai-responses", model: "gpt-5.4" }},
                           default_model: "gpt-5.4", credential: {{ ready: true }}, models: ["gpt-5.4"] }},
                    ],
                }};
            }}
            if (url === "/api/review") {{
                window.__reviewSent.push(body);
                return {{ id: {sid!r}, title: "Review matopt#289", kind: "review" }};
            }}
            const res = await window.__origApi(url, body);
            if (url.startsWith("/api/state") && res?.projects) {{ window.__overviewLoads += 1; return inject(res); }}
            return res;
        }};
        loadOverview.req = (loadOverview.req || 0) + 1;
        inject(view.overview);
        drawSessions();
    }})()""")
    try:
        # 1. Parent session used Gemini -> default selected review model is Claude (different family).
        page.wait_for("Boolean(document.querySelector('#sessions .pr-strip'))")
        page.eval("document.querySelector('#sessions .pr-strip').click()")
        page.wait_for("Boolean(document.querySelector('.pop.pr-pop .pr-pop-review'))")
        page.eval("document.querySelector('.pop.pr-pop .pr-pop-review').click()")
        page.wait_for("Boolean(document.querySelector('dialog.review-pr-dialog[open]'))")

        selected = page.eval("document.querySelector('dialog.review-pr-dialog .review-model-opt.selected')?.dataset.model")
        assert selected == "claude-opus-4-6"
        ordered = page.eval("[...document.querySelectorAll('dialog.review-pr-dialog .review-model-opt')].map(b => b.dataset.model)")
        assert ordered == ["claude-opus-4-6", "gpt-5.4", "gemini-2.5-pro"]

        page.eval("document.querySelector('dialog.review-pr-dialog button.ink').click()")
        page.wait_for("window.__reviewSent.length === 1 && window.__overviewLoads >= 1")
        req = page.eval("window.__reviewSent[0]")
        assert req == {
            "target": "https://github.com/acme/matopt/pull/289",
            "parent_id": sid,
            "model": "claude-opus-4-6",
            "connection_id": "claude-conn",
        }

        # 2. Parent session used Claude -> default selected review model is Gemini, and user can pick GPT.
        page.eval("""(() => {
            window.__parentModel = "claude-opus-4-6";
            const s = view.overview.projects.flatMap(p => p.sessions).find(x => x.prs?.length)
                || view.overview.no_project?.sessions?.find(x => x.prs?.length);
            if (s) s.model = "claude-opus-4-6";
            drawSessions();
        })()""")
        page.eval("document.querySelector('#sessions .pr-strip').click()")
        page.wait_for("Boolean(document.querySelector('.pop.pr-pop .pr-pop-review'))")
        page.eval("document.querySelector('.pop.pr-pop .pr-pop-review').click()")
        page.wait_for("Boolean(document.querySelector('dialog.review-pr-dialog[open]'))")

        selected2 = page.eval("document.querySelector('dialog.review-pr-dialog .review-model-opt.selected')?.dataset.model")
        assert selected2 == "gemini-2.5-pro"
        # Pick GPT explicitly and start review.
        page.eval("document.querySelector('dialog.review-pr-dialog .review-model-opt[data-model=\"gpt-5.4\"]').click()")
        page.eval("document.querySelector('dialog.review-pr-dialog button.ink').click()")
        page.wait_for("window.__reviewSent.length === 2")
        req2 = page.eval("window.__reviewSent[1]")
        assert req2 == {
            "target": "https://github.com/acme/matopt/pull/289",
            "parent_id": sid,
            "model": "gpt-5.4",
            "connection_id": "openai-conn",
        }
    finally:
        page.eval("api = window.__origApi; delete window.__origApi; delete window.__reviewSent; delete window.__parentModel; delete window.__overviewLoads;")
    assert not page.exceptions


def test_open_pr_chip_visibility_and_message_send(chrome_page, client):
    from test_no_project import record

    sid = create(client, True)
    record(client.hub.controller(sid).dir, "Feature work", 1)
    page = chrome_page
    start(page, client, sid)
    page.wait_for("Boolean(document.querySelector('#composer .bar .chip.open-pr'))")
    page.eval("""(() => {
        window.__openPrSummary = {
            repo: true, branch: "feat/demo", default: "main", changes: 0, ahead: 0, pr: null,
        };
        window.__openPrSent = [];
        window.__origApi = api;
        api = async (url, body) => {
            if (url.startsWith("/api/workbench/git-summary?")) return window.__openPrSummary;
            if (url.endsWith("/message")) {
                window.__openPrSent.push({ url, body });
                return { result: "started" };
            }
            return window.__origApi(url, body);
        };
    })()""")
    try:
        # Clean repo: hidden
        page.eval("window.freehandPanels.refresh()")
        page.wait_for("document.querySelector('#composer .bar .chip.open-pr').hidden === true")

        # Local changes present: visible and sends commit+push+PR prompt
        page.eval("window.__openPrSummary = { ...window.__openPrSummary, changes: 2 }; window.freehandPanels.refresh()")
        page.wait_for("document.querySelector('#composer .bar .chip.open-pr').hidden === false")
        assert page.eval("document.querySelector('#composer .bar .chip.open-pr').textContent") == "Open PR"
        page.eval("document.querySelector('#composer .bar .chip.open-pr').click()")
        page.wait_for("window.__openPrSent.length === 1 && !view.sending")
        sent = page.eval("window.__openPrSent[0]")
        assert sent["url"].endswith(f"/api/sessions/{sid}/message")
        assert sent["body"]["text"] == "Please commit the local changes, push the branch, and open a pull request."

        # Already has an open PR on this branch: hidden
        page.eval("""(() => {
            window.__openPrSummary = {
                ...window.__openPrSummary,
                pr: { number: 42, state: "OPEN", url: "https://github.com/acme/demo/pull/42" },
            };
            window.freehandPanels.refresh();
        })()""")
        page.wait_for("document.querySelector('#composer .bar .chip.open-pr').hidden === true")
    finally:
        page.eval("api = window.__origApi; delete window.__origApi; delete window.__openPrSummary; delete window.__openPrSent;")
    assert not page.exceptions


def test_parent_row_shows_child_status_rollup_and_resumes_failed_children(chrome_page, client):
    from test_no_project import record

    parent = create(client, True)
    c1, c2 = create(client, True), create(client, True)
    record(client.hub.controller(parent).dir, "Parent task", 1)
    record(client.hub.controller(c1).dir, "Child running", 1)
    record(client.hub.controller(c2).dir, "Child failed", 1)
    client.hub.set_parent(c1, parent)
    client.hub.set_parent(c2, parent)
    client.hub.controller(c1).busy = True
    client.hub.controller(c2).emit({"type": "turn_end", "status": "error", "summary": "Timeout"})
    try:
        page = chrome_page
        start(page, client, parent)
        page.wait_for(f"""Boolean(document.querySelector('[data-menu="session:{parent}"]'))""")
        row_sel = f"""document.querySelector('[data-menu="session:{parent}"]').closest('.row')"""
        assert page.eval(f"{row_sel}.querySelector('.child-stat.working')?.textContent") == "1"
        assert page.eval(f"{row_sel}.querySelector('.child-stat.failed')?.textContent") == "1"
        page.eval("""(() => {
            window.__resumed = [];
            const orig = api;
            api = (path, body) => {
                if (path.endsWith('/message')) {
                    window.__resumed.push([path, body.text]);
                    return Promise.resolve({result: 'started'});
                }
                return orig(path, body);
            };
        })()""")
        page.eval(f"""document.querySelector('[data-menu="session:{parent}"]').click()""")
        page.wait_for("Boolean(document.querySelector('.pop'))")
        items = page.eval("[...document.querySelectorAll('.pop button')].map(b => b.textContent)")
        assert "Resume failed children (1)" in items
        page.eval("[...document.querySelectorAll('.pop button')]"
                  ".find(b => b.textContent === 'Resume failed children (1)').click()")
        page.wait_for("window.__resumed.length === 1")
        assert page.eval("window.__resumed[0]") == [f"/api/sessions/{c2}/message",
                                                    "Continue from where you left off."]
        assert not page.exceptions
    finally:
        client.hub.controller(c1).busy = False


def test_diff_review_queue_batches_multiple_comments_into_prompt(chrome_page, client):
    sid = create(client, True)
    c = client.hub.controller(sid)
    (c.cwd / "demo.py").write_text("a = 1\nb = 2\n")
    c.snaps.checkpoint("before")
    (c.cwd / "demo.py").write_text("a = 10\nb = 20\n")
    page = chrome_page
    start(page, client, sid)
    page.eval("void showChanges()")
    page.wait_for("Boolean(document.querySelector('#drawer-body .d-file'))")
    page.eval("""(() => {
        window.freehandReview.add('demo.py', '1', 'a = 10', 'Use a constant');
        window.freehandReview.add('demo.py', '2', 'b = 20', 'Add a docstring');
    })()""")
    page.wait_for("document.querySelectorAll('.review-queue-item').length === 2")
    assert "2 review comments" in page.eval("document.querySelector('.review-queue-count').textContent")
    page.eval("document.querySelector('.review-send-all').click()")
    page.wait_for("!document.querySelector('.review-queue')")
    val = page.eval("input.value")
    assert "1. `demo.py:1`" in val and "Use a constant" in val
    assert "2. `demo.py:2`" in val and "Add a docstring" in val
    assert not page.exceptions


def test_review_pr_button_starts_review_session_with_visible_badge(chrome_page, client, monkeypatch):
    from freehand.control import Controller
    from test_no_project import record

    monkeypatch.setattr(Controller, "send", lambda self, text, images=(), mode="steer": "started")
    sid = create(client, True)
    record(client.hub.controller(sid).dir, "Normal session", 1)
    page = chrome_page
    start(page, client, sid)
    page.wait_for("Boolean($('review-pr'))")
    # Click Review PR button, enter a PR URL, and submit
    page.eval("$('review-pr').click()")
    page.wait_for("dialog.open && Boolean(dialog.querySelector('input'))")
    page.eval("""(() => {
        const inp = dialog.querySelector('input');
        inp.value = 'https://github.com/acme/matopt/pull/99';
        dialog.querySelector('form').requestSubmit();
    })()""")
    page.wait_for("view.state?.kind === 'review'")
    assert page.eval("!$('kind-badge').hidden && $('kind-badge').textContent === 'Review'")
    # Sidebar row for the new review session shows the Review badge
    new_id = page.eval("view.session")
    record(client.hub.controller(new_id).dir, "Review matopt#99", 1)
    page.eval("void loadOverview()")
    page.wait_for(f"""Boolean(document.querySelector('[data-menu="session:{new_id}"]')"""
                  f"""?.closest('.row')?.querySelector('.kind-badge.review'))""")
    assert not page.exceptions
