"""Everyday interrupted journeys: deterministic slow/failing requests, real pointer and keyboard input."""
from __future__ import annotations

import json

import pytest

from browser_ui import click, key, review_screenshots
from freehand import inputs
from freehand.control import ControlError
import test_web_e2e as e2e
import test_workbench as wb
from test_no_project import record
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


@pytest.fixture()
def daily(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.set_viewport(1440, 900)
    click(chrome_page, "#input")
    chrome_page.call("Input.insertText", {"text": "Unsent daily draft"})
    yield chrome_page
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions


def hold_requests(page, condition):
    page.eval("window.dailyApi = api; window.held = []; api = (path, body) => { "
              f"if ({condition}) return new Promise((resolve, reject) => "
              "held.push({path, body, resolve, reject, resume: () => dailyApi(path, body).then(resolve, reject)})); "
              "return dailyApi(path, body); }")


def terminal_requests(page):
    hold_requests(page, "path.startsWith('/api/workbench/terminal')")


def test_settings_responds_immediately_and_can_cancel_a_slow_open(daily):
    hold_requests(daily, "path.startsWith('/api/settings') && !body")
    click(daily, "#settings")
    assert daily.eval("dialog.open && dialog.classList.contains('settings')")
    assert daily.eval("dialog.textContent.includes('Loading')")
    click(daily, "[aria-label='Close settings']")
    daily.eval("held[0].resume()")
    assert daily.eval("!dialog.open && input.value === 'Unsent daily draft'")


def test_settings_failed_load_retries_in_place(daily):
    hold_requests(daily, "path.startsWith('/api/settings') && !body")
    click(daily, "#settings")
    daily.eval("held[0].reject(new Error('Settings temporarily unavailable'))")
    daily.wait_for("dialog.open && Boolean(dialog.querySelector('.settings-retry'))", timeout=3)
    assert daily.eval("dialog.textContent.includes('Settings temporarily unavailable')")
    review_screenshots(daily, "settings-load-error")
    click(daily, ".settings-retry")
    daily.eval("held[1].resume()")
    daily.wait_for("Boolean(dialog.querySelector('[data-tab=account].on'))")
    click(daily, "[aria-label='Close settings']")
    assert daily.eval("input.value === 'Unsent daily draft'")


def test_late_settings_open_cannot_replace_the_latest_page(daily):
    hold_requests(daily, "path.startsWith('/api/settings') && !body")
    daily.eval("void openSettings('account'); void openSettings('about')")
    daily.eval("held[1].resume()")
    daily.wait_for("Boolean(dialog.querySelector('[data-tab=about].on'))")
    daily.eval("held[0].resume()")
    assert daily.eval("dialog.querySelector('[data-tab=about]')?.classList.contains('on')")


def test_search_results_refresh_cannot_swallow_a_click_in_progress(daily, client):
    target = wb.create(client, True)
    record(client.hub.controller(target).dir, "Search target")
    daily.eval("loadOverview()")
    hold_requests(daily, "path.startsWith('/api/search?')")
    click(daily, "#quick")
    daily.wait_for("document.activeElement.matches('.palette-search')")
    daily.call("Input.insertText", {"text": "Search target"})
    daily.wait_for("held.length === 1")
    x, y = daily.eval("(() => {const r = document.querySelector('#palette-option-0').getBoundingClientRect(); "
                      "return [r.x+r.width/2, r.y+r.height/2]})()")
    daily.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y,
                                           "button": "left", "clickCount": 1})
    daily.eval(f"held[0].resolve({{hits:[{{id:{json.dumps(target)},title:'Search target'}}],projects:[]}})")
    daily.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y,
                                           "button": "left", "clickCount": 1})
    daily.wait_for(f"!dialog.open && view.session === {json.dumps(target)}", timeout=3)


def test_external_dialog_close_settles_and_does_not_close_a_replacement(daily):
    daily.eval("window.answered = false; void askText('Rename', 'New title').then(() => answered = true)")
    daily.eval("dialog.close()")
    daily.wait_for("answered", timeout=2)
    daily.eval("window.firstAnswer = false; window.nextAnswer = false; "
               "void askText('First', '').then(() => firstAnswer = true); "
               "void askText('Next', '').then(() => nextAnswer = true)")
    daily.wait_for("firstAnswer")
    assert daily.eval("dialog.open && dialog.textContent.includes('Next') && !nextAnswer")
    key(daily, "Escape")
    daily.wait_for("nextAnswer")


@pytest.mark.parametrize("stage", ["list", "start"])
def test_hiding_a_loading_terminal_keeps_it_hidden_and_preserves_focus(daily, stage):
    terminal_requests(daily)
    key(daily, "j", 2)
    assert daily.eval("!document.querySelector('.termdock').hidden")
    if stage == "start":
        daily.eval("held[0].resolve({items: []})")
        daily.wait_for("held.some(r => r.body?.action === 'start')")
    click(daily, "[aria-label='Hide the terminal']")
    if stage == "list":
        daily.eval("held[0].resolve({items: []})")
    else:
        daily.eval("held.find(r => r.body?.action === 'start').resolve({id:'old-terminal', cwd:'/tmp', exit:null})")
    assert daily.eval("document.querySelector('.termdock').hidden")
    assert daily.eval("document.activeElement === input && input.value === 'Unsent daily draft'")
    if stage == "list":
        assert daily.eval("!held.some(r => r.body?.action === 'start')")


def test_repeated_terminal_open_does_not_create_multiple_shells(daily):
    terminal_requests(daily)
    daily.eval("freehandPanels.terminal.show(); freehandPanels.terminal.show(); void freehandPanels.terminal.show()")
    assert daily.eval("held.filter(r => !r.body).length") == 1
    daily.eval("held[0].resolve({items: []})")
    daily.wait_for("held.some(r => r.body?.action === 'start')")
    daily.eval("void freehandPanels.terminal.show()")
    assert daily.eval("held.filter(r => r.body?.action === 'start').length") == 1
    assert daily.eval("held.filter(r => !r.body).length") == 1


@pytest.mark.parametrize("stage", ["list", "start"])
def test_terminal_late_response_stays_with_its_original_conversation(daily, client, stage):
    second = wb.create(client, True)
    terminal_requests(daily)
    key(daily, "j", 2)
    if stage == "start":
        daily.eval("held[0].resolve({items: []})")
        daily.wait_for("held.some(r => r.body?.action === 'start')")
    daily.eval(f"openSession({json.dumps(second)})")
    daily.wait_for("held.filter(r => !r.body && !r.path.includes('after=')).length === 2")
    daily.eval("held.filter(r => !r.body && !r.path.includes('after='))[1].resolve({items: "
               "[{id:'current-terminal', name:'Current conversation shell', cwd:'/tmp', exit:null}]})")
    daily.wait_for("document.querySelector('.term-tabs').textContent.includes('Current conversation shell')")
    reply = "{id:'old-terminal', name:'Old conversation shell', cwd:'/tmp', exit:null}"
    if stage == "list":
        daily.eval(f"held[0].resolve({{items: [{reply}]}})")
    else:
        daily.eval(f"held.find(r => r.body?.action === 'start').resolve({reply})")
    assert daily.eval("!document.querySelector('.term-tabs').textContent.includes('Old conversation shell')")
    daily.eval("document.querySelector('.term-input').value = 'pwd'; "
               "document.querySelector('.term-input').dispatchEvent(new Event('input'))")
    request = daily.eval("held.find(r => r.body?.action === 'input').body")
    assert request["id"] == "current-terminal"
    assert request["session"] == second


@pytest.mark.parametrize("width", [390, 1000, 1200])
def test_hidden_sidebar_is_not_keyboard_reachable_and_escape_closes_the_top_layer(daily, width):
    daily.set_viewport(width, 800)
    click(daily, ".panel-toggle")
    daily.eval("$('input').focus()")
    for _ in range(24):
        key(daily, "Tab")
        assert daily.eval("!$('side').contains(document.activeElement)")
    key(daily, "b", 2)
    assert daily.eval("$('app').classList.contains('nav')")
    key(daily, "Escape")
    assert daily.eval("!$('app').classList.contains('nav') && !$('drawer').hidden")
    assert daily.eval("!$('side').contains(document.activeElement)")


def test_native_shortcuts_respect_the_same_modal_boundary_as_page_keys(client, chrome_page):
    chrome_page.call("Page.addScriptToEvaluateOnNewDocument", {"source":
        "window.freehandDesktop = {platform: 'linux', onCommand: fn => window.nativeCommand = fn};"})
    sid = wb.create(client)
    start(chrome_page, client, sid)
    key(chrome_page, ",", 2)
    chrome_page.wait_for("Boolean(dialog.querySelector('[data-tab=account].on'))")
    for command in ["new", "find", "findtext", "sidebar"]:
        chrome_page.eval(f"nativeCommand({json.dumps(command)})")
        assert chrome_page.eval(f"dialog.open && view.session === {json.dumps(sid)}")
        assert chrome_page.eval("dialog.classList.contains('settings') && $('findbar').hidden")
    chrome_page.eval("void confirmDialog('Delete?', 'Keep this confirmation', 'Delete')")
    chrome_page.wait_for("Boolean(document.querySelector('dialog.stacked[open]'))")
    chrome_page.eval("nativeCommand('new')")
    assert chrome_page.eval("dialog.open && Boolean(document.querySelector('dialog.stacked[open]'))")
    key(chrome_page, "Escape")
    click(chrome_page, "[aria-label='Close settings']")
    chrome_page.eval("nativeCommand('new')")
    chrome_page.wait_for("view.session === null")
    assert not chrome_page.exceptions


@pytest.mark.parametrize("next_action", ["plain-text", "slash-command", "switch-session", "escape"])
def test_slow_file_suggestions_cannot_return_after_the_person_moves_on(daily, client, next_action):
    hold_requests(daily, "path.startsWith('/api/files?')")
    daily.eval("input.select()")
    daily.call("Input.insertText", {"text": "@notes"})
    daily.wait_for("held.length === 1")
    if next_action == "switch-session":
        second = wb.create(client, True)
        daily.eval(f"openSession({json.dumps(second)})")
    elif next_action == "escape":
        key(daily, "Escape")
    else:
        daily.eval("input.select()")
        daily.call("Input.insertText", {"text": "Plain message" if next_action == "plain-text" else "/help"})
    before = daily.eval("input.value")
    daily.eval("held[0].resolve({files:['stale-file.txt']})")
    assert daily.eval("!view.popupItems.some(item => item.key === 'stale-file.txt')")
    assert daily.eval("input.value") == before


def test_terminal_failure_offers_retry_without_losing_the_draft(daily):
    terminal_requests(daily)
    key(daily, "j", 2)
    daily.eval("held[0].reject(new Error('Terminal temporarily unavailable'))")
    daily.wait_for("Boolean(document.querySelector('.term-status button'))")
    click(daily, ".term-status button")
    daily.eval("held[1].resolve({items: [{id:'recovered',name:'Recovered shell',cwd:'/tmp',exit:null}]})")
    daily.wait_for("document.querySelector('.term-tabs').textContent.includes('Recovered shell')")
    click(daily, "[aria-label='Hide the terminal']")
    assert daily.eval("document.activeElement === input && input.value === 'Unsent daily draft'")


@pytest.mark.parametrize("action", ["send", "retry"])
def test_late_send_acknowledgement_cannot_restore_an_already_finished_spinner(daily, action):
    hold_requests(daily, "path.endsWith('/message')")
    if action == "send":
        key(daily, "Enter")
    else:
        daily.eval("window.withHeldMessages = api; api = (path, body) => path.endsWith('/rewind') "
                   "? Promise.resolve({history:[],state:{...view.state},pictures:[]}) : withHeldMessages(path, body); "
                   "void tryAgain(0, 'Try again')")
    daily.wait_for("held.length === 1")
    daily.eval("show({type:'user',text:'Try again',n:0}); "
               "show({type:'idle', state:{...view.state, busy:false, stopping:false}}); "
               "held[0].resolve({result:'started'})")
    daily.wait_for("!view.sending")
    assert daily.eval("!view.state.busy && !$('send').classList.contains('stop')")
    assert daily.eval("!log.querySelector('.welcome')")



def test_resume_button_on_failed_and_interrupted_receipts(daily):
    daily.eval("""(() => {
        window.__calls = [];
        const orig = api;
        api = (path, body) => {
            if (path.endsWith('/message') || path.endsWith('/rewind')) {
                window.__calls.push([path, body]);
                return Promise.resolve({result: 'started'});
            }
            return orig(path, body);
        };
    })()""")
    daily.eval("show({type:'user', text:'Do the thing', n:0}); "
               "show({type:'turn_end', status:'interrupted', summary:'', "
               "state:{...view.state, busy:false, stopping:false}});")
    assert daily.eval("[...log.querySelectorAll('.receipt .again button')].map(b => b.textContent)") == ["Resume"]
    daily.eval("log.querySelector('.receipt .resume').click()")
    daily.wait_for("window.__calls.length === 1")
    path, body = daily.eval("window.__calls[0]")
    assert path.endswith("/message") and body == {"text": "Continue from where you left off."}
    # error receipt shows both Resume and Try again inside a single .again wrapper, cleared on next user turn
    daily.eval("show({type:'user', text:'Next', n:1});")
    assert daily.eval("log.querySelectorAll('.again').length") == 0
    daily.eval("show({type:'turn_end', status:'error', summary:'Boom'});")
    assert daily.eval("[...log.querySelectorAll('.receipt .again button')].map(b => b.textContent)") == [
        "Resume", "Try again",
    ]
    assert daily.eval("log.querySelectorAll('.receipt .again').length") == 1

def test_shell_escape_during_process_start_is_not_lost(client, monkeypatch):
    from types import SimpleNamespace

    controller = client.hub.controller(wb.create(client))
    process = SimpleNamespace(returncode=None)
    stopped = []

    def run(command, cwd, limit, started):
        with pytest.raises(ControlError, match="already running"):
            controller.shell("second command", share=False)
        controller.interrupt()
        started(process)
        return -15, ""

    def stop(proc):
        stopped.append(proc)
        proc.returncode = -15

    monkeypatch.setattr(inputs, "run_shell", run)
    monkeypatch.setattr(inputs, "stop_shell", stop)
    result = controller.shell("sleep 30", share=False)
    assert stopped == [process]
    assert "[stopped]" in result["output"]


@pytest.mark.parametrize("after_settings", ["reopen", "folder"])
def test_settings_does_not_disable_the_files_panel_and_can_be_reopened(daily, client, after_settings):
    folder = client.hub.cwd / "daily-folder"
    folder.mkdir()
    (folder / "daily.txt").write_text("File panel still works after Settings")
    daily.eval("freehandPanels.openPanel('files')")
    daily.wait_for("Boolean(document.querySelector('.file-name'))")
    for _ in range(2 if after_settings == "reopen" else 1):
        daily.eval("void freehandWorkbench.open('appearance')")
        daily.wait_for("dialog.open && Boolean(dialog.querySelector('.workbench select'))", timeout=3)
        click(daily, "[aria-label='Close settings']")
    click(daily, ".file-name")
    daily.wait_for("document.querySelector('.file-tree').textContent.includes('daily.txt')", timeout=3)
    click(daily, ".file-name")
    daily.wait_for("$('drawer-body').textContent.includes('File panel still works after Settings')", timeout=3)


@pytest.mark.parametrize("width,theme,language", [(1440, "light", "en"), (1000, "dark", "en"), (390, "dark", "zh")])
def test_daily_round_trip_preserves_each_draft_and_attachment(client, chrome_page, width, theme, language):
    first, second = wb.create(client), wb.create(client, True)
    for sid, title in [(first, "Daily Alpha"), (second, "Daily Beta")]:
        record(client.hub.controller(sid).dir, title)
    page = chrome_page
    start(page, client, first)
    page.set_viewport(width, 800)
    page.eval(f"keep('freehand.appearance', {{language:{json.dumps(language)}}}); freehandStorage.flush()")
    page.eval("window.dailyReloadMarker = true")
    page.call("Page.reload")
    page.wait_for("!window.dailyReloadMarker && document.readyState === 'complete' && typeof view !== 'undefined'")
    page.wait_for(f"view.session === {json.dumps(first)} && Boolean(view.state) && Boolean(window.freehandPanels)")
    page.eval(f"applyTheme({json.dumps(theme)})")
    click(page, "#input")
    page.call("Input.insertText", {"text": "Alpha draft 草稿"})
    page.eval("attach([new File(['Daily notes'], 'daily-notes.txt', {type:'text/plain'})])")
    page.wait_for("view.files.length === 1")

    click(page, ".workspace-menu")
    click(page, ".workspace-overview [role=menuitem]:first-child")
    page.wait_for("Boolean(document.querySelector('.workbench[data-section=files]'))")
    key(page, "Escape")
    key(page, ",", 2)
    page.wait_for("Boolean(dialog.querySelector('.card, .models-hero'))")
    review_screenshots(page, f"daily-settings-{width}")
    key(page, "Escape")
    assert page.eval("!dialog.open && !document.querySelector('.pop')")

    def switch(sid, title):
        key(page, "k", 2)
        page.wait_for("document.activeElement.matches('.palette-search')")
        page.call("Input.insertText", {"text": title})
        # the server's results draw the list again: a click aimed before that can land on another row
        page.wait_for(f"document.querySelector('#palette-option-0 .name')?.textContent === {json.dumps(title)} "
                      "&& !dialog.querySelector('[role=status]').textContent.startsWith('Searching')")
        click(page, "#palette-option-0")
        page.wait_for(f"view.session === {json.dumps(sid)} && document.activeElement === input")

    switch(second, "Daily Beta")
    assert page.eval("input.value === '' && view.files.length === 0")
    page.call("Input.insertText", {"text": "Beta draft"})
    key(page, "n", 2)
    assert page.eval("view.session === null && input.value === ''")
    page.call("Input.insertText", {"text": "New unsent conversation"})
    switch(first, "Daily Alpha")
    assert page.eval("input.value === 'Alpha draft 草稿' && view.files[0]?.name === 'daily-notes.txt'")
    click(page, "#title")
    page.call("Input.insertText", {"text": "Cancelled rename"})
    key(page, "Escape")
    assert page.eval("$('title').textContent") == "Daily Alpha"
    key(page, "j", 2)
    page.wait_for("Boolean(document.querySelector('.term-tab'))")
    key(page, "j", 2)
    assert page.eval("document.querySelector('.termdock').hidden && document.activeElement === input")
    switch(second, "Daily Beta")
    assert page.eval("input.value") == "Beta draft"
    page.eval("keepDraft(); saveDrafts(); freehandStorage.flush()")
    page.eval("window.dailyReloadMarker = true")
    page.call("Page.reload")
    page.wait_for("!window.dailyReloadMarker && document.readyState === 'complete' && typeof view !== 'undefined'")
    page.wait_for(f"view.session === {json.dumps(second)} && input.value === 'Beta draft'")
    switch(first, "Daily Alpha")
    page.wait_for("view.files[0]?.name === 'daily-notes.txt'")
    assert page.eval("input.value") == "Alpha draft 草稿"
    assert not page.exceptions
    for sid in (first, second):
        assert client.hub.controller(sid).agent.meta["model_calls"] == 0



def test_right_click_quote_in_prompt_and_clean_response_selection(daily):
    import json
    sample = "First line\n\n```python\nx = 1\n```\n\nSecond line"
    daily.eval(f"show({{type:'assistant', text:{json.dumps(sample)}, n:0}});")
    daily.wait_for("Boolean(log.querySelector('.say .code-bar'))")
    assert daily.eval("getComputedStyle(log.querySelector('.say .code-bar')).userSelect") == "none"
    open_menu = """(() => {
        const p = log.querySelector('.say p');
        const range = document.createRange();
        range.selectNodeContents(p);
        const sel = getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        const box = p.getBoundingClientRect();
        p.dispatchEvent(new MouseEvent('contextmenu', {
            bubbles: true, cancelable: true, clientX: box.left + 10, clientY: box.top + 5,
        }));
    })()"""
    height_before = daily.eval("input.getBoundingClientRect().height")
    daily.eval(open_menu)
    daily.wait_for("Boolean(document.querySelector('.pop.quote-menu'))")
    items = daily.eval("[...document.querySelectorAll('.pop.quote-menu button')].map(b => b.textContent)")
    assert items == ["Quote in prompt", "Explain this", "Do it", "Copy"]
    daily.eval("document.querySelector('.pop.quote-menu button').click()")
    expected = "Unsent daily draft\n\n> First line\n\n"
    assert daily.eval("input.value") == expected
    assert daily.eval("document.activeElement === input")
    assert daily.eval("[input.selectionStart, input.selectionEnd]") == [len(expected), len(expected)]
    assert daily.eval("input.getBoundingClientRect().height") > height_before

    # Direct commands send immediately without clobbering the draft in input
    daily.eval("""(() => {
        window.__directSent = [];
        window.__origApi = api;
        api = async (url, body) => {
            if (url.endsWith('/message')) {
                window.__directSent.push(body);
                return { result: 'started' };
            }
            return window.__origApi(url, body);
        };
    })()""")
    try:
        for label in ("Explain this", "Do it"):
            daily.eval(open_menu)
            daily.wait_for("Boolean(document.querySelector('.pop.quote-menu'))")
            daily.eval(
                f"[...document.querySelectorAll('.pop.quote-menu button')]"
                f".find(b => b.textContent === {json.dumps(label)}).click()"
            )
            daily.wait_for("!view.sending")
        sent = daily.eval("window.__directSent")
        assert [m["text"] for m in sent] == ["> First line\n\nExplain this", "> First line\n\nDo it"]
        assert daily.eval("input.value") == expected
    finally:
        daily.eval("api = window.__origApi; delete window.__origApi; delete window.__directSent;")


def test_large_history_is_windowed_and_expands_on_click(daily):
    daily.eval("""(() => {
        const events = [];
        for (let i = 0; i < 120; i++) {
            events.push({type: 'user', text: 'Prompt ' + i, n: i, at: 1000 + i});
            events.push({type: 'assistant', text: 'Reply ' + i, at: 1000 + i});
        }
        drawHistory(events, false);
    })()""")
    assert daily.eval("Boolean(log.querySelector('.history-more'))")
    assert daily.eval("log.querySelectorAll('.you').length") < 120
    assert daily.eval("view.sent.length") == 120
    daily.eval("log.querySelector('.history-more').click()")
    assert daily.eval("!log.querySelector('.history-more')")
    assert daily.eval("log.querySelectorAll('.you').length") == 120


def test_quote_menu_closes_on_outside_click_and_send_clears_draft_images(daily):
    import json
    sample = "Selectable line"
    daily.eval(f"show({{type:'assistant', text:{json.dumps(sample)}, n:0}});")
    daily.eval("""(() => {
        const p = log.querySelector('.say p');
        const range = document.createRange();
        range.selectNodeContents(p);
        const sel = getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        const box = p.getBoundingClientRect();
        p.dispatchEvent(new MouseEvent('contextmenu', {
            bubbles: true, cancelable: true, clientX: box.left + 10, clientY: box.top + 5,
        }));
    })()""")
    daily.wait_for("Boolean(document.querySelector('.pop.quote-menu'))")
    daily.eval("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
    daily.wait_for("!document.querySelector('.pop.quote-menu')")
    assert not daily.exceptions

    # Compact 1-row primary-nav: #new, #quick, and #inbox share the same vertical row
    tops = daily.eval("[['new','quick','inbox'].map(id => Math.round($(id).getBoundingClientRect().top))][0]")
    assert max(tops) - min(tops) <= 4, f"primary-nav buttons not on one row: {tops}"

    # Sending a message with an image clears persisted draftImages
    daily.eval("""(() => {
        const orig = api;
        api = (path, body) => path.endsWith('/message') ? Promise.resolve({result: 'started'}) : orig(path, body);
        view.images = [{name: 'shot.png', data: 'data:image/png;base64,AA==', url: 'data:image/png;base64,AA=='}];
        keepDraft();
        input.value = 'hi';
        document.getElementById('composer').requestSubmit();
    })()""")
    daily.wait_for("!view.sending")
    assert daily.eval("!(draftKey() in JSON.parse(localStorage.getItem('freehand.draftImages') || '{}'))")


def test_mermaid_code_block_renders_svg_diagram_with_source_toggle(daily):
    import json
    sample = "```mermaid\nflowchart LR\n  A[Start] --> B[End]\n```"
    daily.eval(f"show({{type:'assistant', text:{json.dumps(sample)}, n:0}});")
    daily.wait_for("Boolean(log.querySelector('.mermaid-stage svg'))")
    assert daily.eval("log.querySelector('.code.mermaid-block').classList.contains('show-preview')")
    # Toggle to Source and back to Preview
    daily.eval("log.querySelector('.code.mermaid-block [data-preview]').click()")
    assert daily.eval("!log.querySelector('.code.mermaid-block').classList.contains('show-preview')")
    assert daily.eval("log.querySelector('.code.mermaid-block [data-preview]').textContent") == "Preview"
    daily.eval("log.querySelector('.code.mermaid-block [data-preview]').click()")
    assert daily.eval("log.querySelector('.code.mermaid-block').classList.contains('show-preview')")
    assert not daily.exceptions


def test_handoff_to_fresh_session_from_menu_palette_and_slash_command(daily, client, monkeypatch):
    import json
    from freehand import session

    summary = "## Goal\nShip handoff.\n\n## Open next steps\nWrite docs."
    monkeypatch.setattr(session, "handoff_summary", lambda d: summary)

    orig_sid = daily.eval("view.session")
    session.set_title(session.sessions_dir() / orig_sid, "Long work")
    daily.eval("openSession(view.session)")
    daily.wait_for("view.state && view.state.title === 'Long work'")

    # 1. Trigger via #more -> More actions… -> Handoff to fresh session
    daily.eval("$('more').click()")
    daily.wait_for("Boolean(document.querySelector('.pop button'))")
    daily.eval("[...document.querySelectorAll('.pop button')]"
               ".find(b => b.textContent === 'More actions…').click()")
    daily.wait_for("[...document.querySelectorAll('.pop button')]"
                   ".some(b => b.textContent === 'Handoff to fresh session')")
    daily.eval("[...document.querySelectorAll('.pop button')]"
               ".find(b => b.textContent === 'Handoff to fresh session').click()")
    daily.wait_for(f"view.session && view.session !== {json.dumps(orig_sid)} "
                   "&& $('input').value.includes('Ship handoff.')")
    second_sid = daily.eval("view.session")
    assert daily.eval("$('input').value") == summary
    assert daily.eval("document.activeElement === $('input')")
    info2 = json.loads((session.sessions_dir() / second_sid / "session.json").read_text(encoding="utf-8"))
    assert info2["title"] == "Long work (handoff)"
    assert info2["handoff_from"] == orig_sid

    # 2. Verify Command Palette offers Handoff to fresh session
    daily.eval("commandPalette()")
    daily.wait_for("Boolean(document.querySelector('.palette-search'))")
    daily.eval("(() => { const s = document.querySelector('.palette-search'); "
               "s.value = 'handoff'; s.dispatchEvent(new Event('input')); })()")
    daily.wait_for("[...document.querySelectorAll('.palette-option .name')]"
                   ".some(n => n.textContent === 'Handoff to fresh session')")
    daily.eval("document.querySelector('dialog.palette').close()")
    daily.wait_for("!document.querySelector('dialog.palette[open]')")

    # 3. Trigger via /handoff slash command
    daily.eval("(() => { $('input').value = '/handoff'; "
               "document.getElementById('composer').requestSubmit(); })()")
    daily.wait_for(f"view.session && view.session !== {json.dumps(second_sid)} "
                   "&& $('input').value.includes('Ship handoff.')")
    third_sid = daily.eval("view.session")
    assert third_sid not in (orig_sid, second_sid)
    assert daily.eval("$('input').value") == summary
    assert daily.eval("document.activeElement === $('input')")
    assert not daily.exceptions
