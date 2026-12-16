"""Composer intent is explicit: steer now or wait for a separate turn, with the keys beside the input."""
from __future__ import annotations

import json

import pytest

import browser_ui as ui
import test_web_timeline as timeline
from freehand import session

page = timeline.page


def test_enter_steers_and_modified_enter_queues_without_breaking_ime_or_newlines(page):
    page.eval("window.intents = []; window.originalSend = send; send = mode => intents.push(mode)")
    page.eval("$('input').focus()")
    ui.key(page, "Enter")
    ui.key(page, "Enter", modifiers=4)
    ui.key(page, "Enter", modifiers=2)
    assert page.eval("intents") == ["steer", "queue", "queue"]
    page.eval("$('input').dispatchEvent(new KeyboardEvent('keydown', "
              "{key:'Enter',isComposing:true,bubbles:true,cancelable:true}))")
    ui.key(page, "Enter", modifiers=8)
    assert page.eval("intents.length") == 3
    assert "\n" in page.eval("$('input').value")
    page.eval("send = originalSend")


@pytest.mark.parametrize(("prefix", "newline"), [("", "\n"), ("1. ", "\n2. ")])
def test_shift_enter_keeps_the_last_line_of_a_wrapped_draft_in_view(page, prefix, newline):
    draft = prefix + "A paragraph that wraps across many lines. " * 100
    page.eval("input.focus()")
    page.call("Input.insertText", {"text": draft})
    page.eval("input.scrollTop = input.scrollHeight")
    assert page.eval("input.scrollTop > 0")
    ui.key(page, "Enter", modifiers=8)
    assert page.eval("input.value") == draft + newline
    assert page.eval("input.selectionStart === input.value.length")
    assert page.eval("input.scrollHeight - input.clientHeight - input.scrollTop") <= 1
    if prefix:
        ui.key(page, "Enter", modifiers=8)  # End the list without losing the blank line.
        assert page.eval("input.value") == draft + "\n"
        assert page.eval("input.scrollHeight - input.clientHeight - input.scrollTop") <= 1


def test_shift_enter_in_the_middle_of_a_long_list_keeps_the_edit_in_view(page):
    before, after = "- item\n" * 40 + "- split", " here\n" + "- item\n" * 40
    page.eval("input.focus()")
    page.call("Input.insertText", {"text": before + after})
    page.eval(f"input.setSelectionRange({len(before)}, {len(before)})")
    top = page.eval("input.scrollTop = Math.round((input.scrollHeight - input.clientHeight) / 2)")
    ui.key(page, "Enter", modifiers=8)
    assert page.eval("input.value") == before + "\n- " + after
    assert page.eval("input.selectionStart") == len(before) + 3
    assert abs(page.eval("input.scrollTop") - top) <= 1


def test_busy_composer_explains_both_intents_and_the_transport_fallback(page):
    page.eval("setState({busy:true,steer:true,project:null}); hint()")
    assert "Enter steers" in page.eval("$('hint').textContent")
    assert "Enter queues" in page.eval("$('hint').textContent")
    page.eval("setState({busy:true,steer:false,project:null}); hint()")
    assert "next step" in page.eval("$('hint').textContent")
    assert "Enter queues" in page.eval("$('hint').textContent")
    page.eval("setState(null)")


def test_new_conversation_uses_readme_lettering_and_a_large_logo_in_default_dark(page):
    assert page.eval("document.documentElement.dataset.theme") == "dark"
    page.eval("view.overview.ready = true; log.replaceChildren(welcome())")
    page.wait_for("log.querySelector('.welcome-tagline img').complete")
    assert page.eval("log.querySelector('.welcome-brand img.on-dark').getBoundingClientRect().width") >= 250
    assert page.eval("log.querySelector('.welcome-tagline img').naturalWidth") > 0
    assert "Your model. Your files." not in page.eval("log.textContent")
    # The asset contains exactly the README's outline, not a platform-dependent approximation of its font.
    box = page.eval("fetch('/welcome-tagline.svg').then(r=>r.text()).then(s=>{"
                    "const holder=document.createElement('div'); holder.innerHTML=s; document.body.append(holder);"
                    "const svg=holder.querySelector('svg'), b=svg.querySelector('path').getBBox();"
                    "const v=svg.viewBox.baseVal;"
                    "const fits=b.x>=v.x && b.y>=v.y && b.x+b.width<=v.x+v.width && b.y+b.height<=v.y+v.height;"
                    "const result={fits,x:b.x,y:b.y,width:b.width,height:b.height}; holder.remove(); return result;})")
    assert box["fits"], json.dumps(box)
    ui.review_screenshots(page, "welcome-composer")


def test_a_new_session_page_writes_its_logo_then_brings_in_the_lettering_and_leaves_the_still_page(page):
    # Frames are stepped by hand: the clock stands still until it is moved, and each frame runs at a chosen time.
    page.call("Emulation.setEmulatedMedia",
              {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]})
    page.eval("Object.defineProperty(navigator, 'webdriver', {get: () => false}); window.clock_ = 0;"
              "performance.now = () => clock_; window.frames_ = [];"
              "window.requestAnimationFrame = cb => frames_.push(cb)")
    step = "(t => { clock_ = t; const q = frames_; window.frames_ = []; q.forEach(f => f(t)); })"
    page.eval("view.overview.ready = true; log.replaceChildren(welcome())")
    page.wait_for("log.querySelectorAll('.welcome-motion').length === 2 && frames_.length > 0")
    # the page's own images are kept, hidden under the drawing
    assert page.eval("[...log.querySelectorAll('.welcome-brand img, .welcome-tagline img')]"
                     ".every(i => getComputedStyle(i).visibility === 'hidden')")
    assert page.eval("getComputedStyle(log.querySelector('.welcome-motion')).position") == "absolute"
    # the mark is written as the opening animation writes it: the film's outline growing along its pen stroke, the
    # lettering not yet there
    page.eval(f"{step}(600)")
    marks = "[...log.querySelectorAll('.welcome-brand .mark path')].map(p => p.getAttribute('d'))"
    film = page.eval("fetch('/splash.svg').then(r => r.text()).then(s => s.match(/ d=\"([^\"]+)\"/)[1])")
    growing = page.eval(marks)
    assert len(set(growing)) == 1 and "A" in growing[0] and growing[0] != film
    line = "log.querySelector('.welcome-tagline .welcome-motion > path')"
    assert page.eval(f"{line}.style.opacity") == "0"
    # drawn again while it plays (a project chosen, then loaded): the new page goes on from there, not blank again
    page.eval("log.replaceChildren(welcome())")
    page.wait_for("log.querySelectorAll('.welcome-motion').length === 2")
    assert page.eval(marks) == growing
    # written, the logo's own mark comes up over it while the logo steps aside: the drawing ends as the page's image
    still = page.eval("fetch('/logo-on-light.svg').then(r => r.text())"
                      ".then(s => s.match(/<path[^>]* d=\"([^\"]+)\"/)[1])")
    page.eval(f"{step}(1600)")
    assert page.eval(marks) == [film] * 10
    over = "log.querySelector('.welcome-brand .mark-still')"
    assert page.eval(f"[...{over}.querySelectorAll('path')].every(p => p.getAttribute('d') === {json.dumps(still)})")
    assert 0 < float(page.eval(f"{over}.style.opacity")) < 1
    # then the lettering comes in from the left behind a soft edge, as the name does
    page.eval(f"{step}(2500)")
    assert page.eval(f"{over}.style.opacity") == "1"
    assert page.eval(f"{line}.getAttribute('mask')").startswith("url(#")
    edge = "+log.querySelector('.welcome-tagline linearGradient[id$=wipe]').getAttribute('x2')"
    middle = page.eval(edge)
    view_box = page.eval("log.querySelector('.welcome-tagline .welcome-motion').viewBox.baseVal.x")
    assert view_box < middle < view_box + 550 and 0 < float(page.eval(f"{line}.style.opacity")) <= 1
    page.eval(f"{step}(3000)")
    assert page.eval(edge) > middle
    page.eval(f"{step}(3300)")
    assert page.eval("log.querySelectorAll('.welcome-motion, .writing').length") == 0
    assert page.eval("[...log.querySelectorAll('.welcome-tagline img')]"
                     ".every(i => getComputedStyle(i).visibility === 'visible')")
    # drawn again in place, after Settings changed, it stays still; so it does under the opening animation
    page.eval("log.replaceChildren(welcome(true))")
    page.eval("document.documentElement.classList.add('splashing'); log.append(welcome());"
              "document.documentElement.classList.remove('splashing')")
    page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
    page.eval("log.append(welcome())")
    assert page.eval("log.querySelectorAll('.welcome-motion, .writing').length") == 0
    assert not page.exceptions


def test_the_pen_reads_outlines_itself_as_the_browser_measures_them(page):
    # The welcome page works its pens out from the path data, not point by point from the browser, which froze the
    # page for most of a second before the drawing began; the points must lie on the same outline.
    result = page.eval("""Promise.all(['/splash.svg', '/welcome-tagline.svg'].map(u => fetch(u).then(r => r.text())))
      .then(([logo, hand]) => {
        const ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns, 'svg');
        document.body.append(svg);
        const outlines = [logo.match(/ d="([^"]+)"/)[1], ...hand.match(/ d="([^"]+)"/)[1].match(/M[^M]*/g)];
        const worst = Math.max(...outlines.map(d => {        // each point against the browser's at the same length
          const p = document.createElementNS(ns, 'path');
          p.setAttribute('d', d);
          svg.append(p);
          const pts = freehandOutline(d, .5), L = p.getTotalLength();
          return Math.max(...pts.map((q, i) => {
            const r = p.getPointAtLength(i * L / pts.length);
            return Math.hypot(r.x - q[0], r.y - q[1]);
          }));
        }));
        const start = performance.now();
        outlines.forEach(d => freehandOutline(d, .35));
        svg.remove();
        return {worst, ms: performance.now() - start, count: outlines.length};
      })""")
    assert result["count"] == 45 and result["worst"] < .5, result
    assert result["ms"] < 200, result


def test_a_steer_receipt_does_not_remove_an_earlier_queued_followup(page):
    page.eval("view.waiting = ['later', 'now'].map(text => {"
              "const n=el('div','note queued',text); n.dataset.text=text; log.append(n); return n;})")
    page.eval("showEvent({type:'user',text:'now',queued:true})")
    assert page.eval("view.waiting.map(n => n.dataset.text)") == ["later"]
    assert page.eval("view.waiting[0].isConnected")


def test_a_queued_note_survives_the_current_turn_and_is_removed_when_its_own_turn_starts(page):
    page.eval("const n=el('div','note queued','later'); n.dataset.text='later'; n.dataset.mode='queue';"
              "log.append(n); view.waiting=[n]")
    page.eval("showEvent({type:'turn_end',status:'replied'})")
    assert page.eval("view.waiting.length === 1 && view.waiting[0].isConnected")
    page.eval("showEvent({type:'user',text:'later',n:1})")
    assert page.eval("view.waiting.length") == 0


def test_failed_turn_returns_queued_text_and_images_to_the_composer(page):
    page.eval("showEvent({type:'returned',texts:['later'],images:[{name:'shot.png',data:'aGVsbG8='}]})")
    assert page.eval("$('input').value") == "later"
    assert page.eval("view.images[0].data") == "aGVsbG8="
    assert page.eval("document.querySelector('#thumbs img').src.startsWith('data:image/')")
    assert "back in the input" in page.eval("$('notice').textContent")


@pytest.mark.parametrize("busy", [False, True])
def test_old_backend_cannot_silently_turn_queue_into_steer(page, busy, tmp_path):
    session.set_trust(tmp_path, True)
    page.eval("api('/api/sessions', {}).then(made => openSession(made.id)).then(() => true)")
    page.eval("delete view.overview.message_modes; "
              f"setState({{...view.state,busy:{str(busy).lower()}}}); "
              "input.value='wait until the turn ends'; "
              "view.images=[{name:'shot.png',data:'aGVsbG8=',url:'data:image/png;base64,aGVsbG8='}]; "
              "view.files=[{name:'notes.txt',path:'/tmp/notes.txt'}]; drawThumbs(); "
              "window.sentRequests=[]; window.composerApi=api; "
              "api=async (path, body) => { if (!path.endsWith('/message')) return composerApi(path, body); "
              "sentRequests.push({path,body}); return {result:'queued'}; }")
    try:
        page.eval("send('queue').then(() => true)")
        assert page.eval("sentRequests") == []
        assert page.eval("input.value") == "wait until the turn ends"
        assert page.eval("view.images.length === 1 && view.files.length === 1 && !view.sending")
        assert "message has not been sent" in page.eval("$('notice').textContent")
        assert "restart the local service" in page.eval("$('notice').textContent")
    finally:
        page.eval("api=composerApi")


@pytest.mark.parametrize("mode,supported", [("steer", True), ("queue", True), ("steer", False)])
def test_composer_sends_explicit_intent_and_keeps_old_backend_steering(page, mode, supported, tmp_path):
    session.set_trust(tmp_path, True)
    page.eval("api('/api/sessions', {}).then(made => openSession(made.id)).then(() => true)")
    page.eval("setState({...view.state,busy:true}); "
              "input.value='follow up'; window.sentRequests=[]; window.composerApi=api; "
              "api=async (path, body) => { if (!path.endsWith('/message')) return composerApi(path, body); "
              "sentRequests.push({path,body}); showEvent({type:'queue_changed',state:{...view.state,"
              "queued_messages:[{id:'q1',text:body.text,mode:body.mode,images:[]}]}}); return {result:'queued'}; }")
    if not supported:
        page.eval("delete view.overview.message_modes")
    try:
        page.eval(f"send('{mode}').then(() => true)")
        assert page.eval("sentRequests.length") == 1
        assert page.eval("sentRequests[0].body.mode") == mode
        assert page.eval("input.value") == ""
        assert page.eval("view.waiting[0].dataset.mode") == mode
    finally:
        page.eval("api=composerApi")


@pytest.fixture()
def queued_session(page, tmp_path, monkeypatch):
    from freehand.control import Controller

    session.set_trust(tmp_path, True)
    controllers = []
    original = Controller.__init__

    def capture(self, *args, **kwargs):
        original(self, *args, **kwargs)
        controllers.append(self)

    monkeypatch.setattr(Controller, "__init__", capture)
    sid = page.eval("api('/api/sessions', {}).then(made => made.id)")
    controller = controllers[-1]
    controller.agent.journal("user", text="Initial request")
    controller.agent.journal("assistant", text="Working on the initial request.")
    controller.mine()  # Fixture setup is not an external edit that should redraw the page during a click.
    controller.busy = True
    page.eval(f"openSession({json.dumps(sid)}).then(() => true)")
    try:
        yield controller
    finally:
        controller.busy = False


def queue_text(page, text):
    page.eval(f"input.value={json.dumps(text)}; send('queue').then(() => true)")
    page.wait_for("view.waiting.length > 0")


def test_pending_message_stays_below_streaming_work_and_expands_full_text(page, queued_session):
    text = "A further question:\n\nSecond paragraph, including <script>literal text</script>.\nLast line."
    queue_text(page, text)
    page.eval("window.originalWaiting=view.waiting[0]; "
              "show({type:'assistant',text:'Another progress message'}); "
              "show({type:'tool_start',name:'bash',args:{command:'echo hi'}}); "
              "show({type:'tool_end',name:'bash',output:'hi',ok:true}); "
              "show({type:'assistant',text:'More progress'}); "
              "show({type:'turn_end',status:'replied',summary:''})")
    assert page.eval("view.waiting[0] === originalWaiting && !log.contains(originalWaiting)")
    assert page.eval("$('outbox').contains(originalWaiting) && !$('outbox').hidden")
    assert page.eval("$('outbox').getBoundingClientRect().bottom <= $('composer').getBoundingClientRect().top")
    assert page.eval("!originalWaiting.querySelector('details').open")
    assert page.eval("getComputedStyle($('outbox')).borderTopWidth") == "0px"
    assert page.eval("getComputedStyle($('outbox')).backgroundColor") == "rgba(0, 0, 0, 0)"
    assert page.eval("!originalWaiting.querySelector('.queue-label')")
    assert page.eval("originalWaiting.querySelector('.queue-preview').checkVisibility()")
    # The larger chevron once set the row's baseline, pushing "take back" below the preview text.
    middles = page.eval("[originalWaiting.querySelector('.queue-preview'), originalWaiting.querySelector('.link'),"
                        " originalWaiting.querySelector('summary')]"
                        ".map(n => { const r = n.getBoundingClientRect(); return r.top + r.height / 2; })")
    assert max(middles) - min(middles) <= 1
    ui.click(page, "#outbox summary")
    assert page.eval("!originalWaiting.querySelector('.queue-preview').checkVisibility()")
    assert page.eval("originalWaiting.querySelector('details').open")
    assert page.eval("originalWaiting.querySelector('.queue-body').textContent") == text
    assert page.eval("!originalWaiting.querySelector('script')")
    page.eval("originalWaiting.querySelector('summary').focus(); setState({...view.state})")
    assert page.eval("document.activeElement === originalWaiting.querySelector('summary')")
    assert page.eval("originalWaiting.querySelector('details').open")
    ui.review_screenshots(page, "queue-expanded")
    page.set_viewport(390, 844)
    assert page.eval("$('outbox').scrollWidth <= $('outbox').clientWidth")
    assert page.eval("originalWaiting.querySelector('.queue-body').getBoundingClientRect().height > 0")
    ui.review_screenshots(page, "queue-mobile")
    ui.click(page, "#outbox summary")
    assert page.eval("!originalWaiting.querySelector('details').open")
    assert page.eval("originalWaiting.querySelector('.queue-preview').checkVisibility()")
    assert page.eval("!originalWaiting.querySelector('.queue-body').checkVisibility()")


def test_switching_conversations_and_reloading_restores_authoritative_queue(page, queued_session):
    controller = queued_session
    text = "Keep waiting\nThis full message must survive navigation."
    queue_text(page, text)
    queue_id = page.eval("view.waiting[0].dataset.id")
    sid = controller.dir.name
    page.eval("api('/api/sessions', {}).then(made => openSession(made.id)).then(() => true)")
    assert page.eval("$('outbox').hidden && view.waiting.length === 0")
    page.eval(f"openSession({json.dumps(sid)}).then(() => true)")
    assert page.eval("view.waiting.map(n => n.dataset.id)") == [queue_id]
    assert page.eval("view.waiting[0].dataset.text") == text
    assert controller.state()["queued_messages"][0]["id"] == queue_id
    page.navigate(page.eval("location.href"))
    page.wait_for("view.waiting.length === 1")
    assert page.eval("view.waiting[0].dataset.id") == queue_id
    ui.click(page, "#outbox summary")
    assert page.eval("document.querySelector('#outbox .queue-body').textContent") == text


def test_restored_queue_can_take_back_exact_duplicate_with_files_and_images(page, queued_session, tmp_path):
    controller = queued_session
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
    file = tmp_path / "notes.txt"
    file.write_text("Notes")
    page.eval(f"view.files=[{{name:'notes.txt',path:{json.dumps(str(file))}}}]; "
              f"view.images=[{{name:'shot.png',data:'{png}',url:'data:image/png;base64,{png}'}}]")
    queue_text(page, "identical")
    first = controller.state()["queued_messages"][0]
    controller.send(first["text"], mode="queue")
    page.wait_for("view.waiting.length === 2")
    second_id = controller.state()["queued_messages"][1]["id"]
    page.eval("clearSession()")
    page.eval(f"openSession({json.dumps(controller.dir.name)}).then(() => true)")
    assert page.eval("view.waiting.length") == 2
    page.eval("input.value='Draft already here'")
    ui.click(page, "#outbox .queued:first-child .link")
    page.wait_for("view.waiting.length === 1 && view.images.length === 1")
    assert page.eval("view.waiting[0].dataset.id") == second_id
    assert page.eval("input.value") == "identical\n\nDraft already here"
    assert page.eval("view.files.map(f => f.path)") == [str(file)]
    assert page.eval("view.images[0].name") == "shot.png"
    assert page.eval("view.images[0].data") == png
    assert not (controller.dir / "images").exists()
    assert controller.state()["queued_messages"][0]["id"] == second_id
    assert len(controller.deferred) == 1


def test_delivery_does_not_remove_identical_deferred_followup_or_resurrect_it(page, queued_session):
    controller = queued_session
    queue_text(page, "same")
    deferred_id = controller.state()["queued_messages"][0]["id"]
    controller.send("same", mode="steer")
    page.wait_for("view.waiting.length === 2")
    controller.agent.take_pending()
    controller.observe("delivered", {"text": "same"})
    page.wait_for("view.waiting.length === 1")
    assert page.eval("view.waiting[0].dataset.id") == deferred_id
    with controller.lock:
        controller.deferred.pop(0)
        controller.forget_waiting("same", "queue")
        controller.emit({"type": "user", "text": "same", "queue_id": deferred_id, "n": 1})
    page.wait_for("view.waiting.length === 0")
    page.eval("setState({...view.state,busy:true})")
    assert page.eval("$('outbox').hidden && view.waiting.length === 0")


def test_late_send_acknowledgement_cannot_recreate_delivered_queue_card(page, queued_session):
    controller = queued_session
    page.eval("window.originalQueueApi=api; api=async (path, body) => { "
              "const result=await originalQueueApi(path, body); "
              "if (path.endsWith('/message')) await new Promise(resolve => window.releaseQueueAck=resolve); "
              "return result; }; input.value='quick follow-up'; void send('queue')")
    try:
        page.wait_for("view.waiting.length === 1 && typeof releaseQueueAck === 'function'")
        entry = controller.state()["queued_messages"][0]
        with controller.lock:
            controller.deferred.pop(0)
            controller.forget_waiting(entry["text"], "queue")
            controller.emit({"type": "user", "text": entry["text"], "queue_id": entry["id"], "n": 1})
        page.wait_for("view.waiting.length === 0")
        page.eval("releaseQueueAck()")
        page.wait_for("!view.sending")
        assert page.eval("$('outbox').hidden && view.waiting.length === 0")
    finally:
        page.eval("api=originalQueueApi")


def test_withdrawal_during_navigation_restores_the_original_conversation_draft(page, queued_session):
    controller = queued_session
    queue_text(page, "Return to the right conversation")
    page.eval("window.originalWithdrawalApi=api; api=async (path, body) => { "
              "const result=await originalWithdrawalApi(path, body); "
              "if (path.endsWith('/unqueue')) await new Promise(resolve => window.releaseWithdrawal=resolve); "
              "return result; }")
    try:
        ui.click(page, "#outbox .link")
        page.wait_for("typeof releaseWithdrawal === 'function'")
        page.eval("api('/api/sessions', {}).then(made => openSession(made.id)).then(() => true)")
        page.eval("input.value='Other conversation draft'; releaseWithdrawal()")
        page.wait_for(f"drafts[{json.dumps(controller.dir.name)}] === 'Return to the right conversation'")
        assert page.eval("input.value") == "Other conversation draft"
        page.eval(f"openSession({json.dumps(controller.dir.name)}).then(() => true)")
        assert page.eval("input.value") == "Return to the right conversation"
        assert page.eval("$('outbox').hidden")
        assert not controller.deferred
    finally:
        page.eval("api=originalWithdrawalApi")


def test_at_session_mentions_filter_navigate_and_insert(page):
    sessions = [
        {"id": "20261211-100000-aaa111", "title": "Fix auth flow", "updated": 100, "asked": 100,
         "project": "FreeHand", "branch": "feat/auth", "busy": False, "status": "idle", "archived": False},
        {"id": "20261211-110000-bbb222", "title": "Deploy worker", "updated": 200, "asked": 200,
         "project": "Infra", "branch": "ops/worker", "busy": True, "status": "working", "archived": False},
        {"id": "20261211-090000-ccc333", "title": "Broken migration", "updated": 90, "asked": 90,
         "project": "Backend", "branch": "fix/db", "busy": False, "status": "failed", "archived": False},
        {"id": "20261211-080000-ddd444", "title": "Archived chat", "updated": 80, "asked": 80,
         "project": "FreeHand", "branch": "old", "busy": False, "status": "idle", "archived": True},
    ]
    overview = {"projects": [{"name": "FreeHand", "path": "/tmp/fh", "sessions": sessions}],
                "no_project": {"name": "No project", "path": None, "sessions": []},
                "pinned": [], "recent": sessions}
    page.eval(f"""(() => {{
      window._origOverview = view.overview;
      window._origCwd = view.cwd;
      window._origSession = view.session;
      view.overview = {json.dumps(overview)};
      view.cwd = null;
      view.session = null;
      setInput("");
      input.focus();
    }})()""")
    try:
        # Typing @ at start opens the popup with active/recent sessions (busy first, archived excluded).
        page.call("Input.insertText", {"text": "@"})
        page.wait_for("!$('popup').hidden && document.querySelectorAll('#popup .popup-session').length === 3")
        rows = page.eval("""[...document.querySelectorAll('#popup .popup-session')].map(b => ({
          id: b.dataset.sessionId,
          title: b.querySelector('.session-title')?.textContent,
          shortId: b.querySelector('.session-id')?.textContent,
          project: b.querySelector('.session-project')?.textContent,
          branch: b.querySelector('.session-branch')?.textContent,
          dot: b.querySelector('.dot')?.className,
          on: b.classList.contains('on'),
        }))""")
        assert [r["id"] for r in rows] == [
            "20261211-110000-bbb222", "20261211-100000-aaa111", "20261211-090000-ccc333",
        ]
        assert rows[0]["title"] == "Deploy worker" and rows[0]["shortId"] == "bbb222"
        assert rows[0]["project"] == "Infra" and rows[0]["branch"] == "ops/worker"
        assert "working" in rows[0]["dot"] and rows[0]["on"] is True
        assert "failed" in rows[2]["dot"]

        # ArrowDown / ArrowUp move the active option; Escape dismisses the popup.
        ui.key(page, "ArrowDown")
        assert page.eval("view.popupAt") == 1
        assert page.eval("document.querySelector('#popup .popup-session.on')?.dataset.sessionId") == (
            "20261211-100000-aaa111"
        )
        ui.key(page, "ArrowUp")
        assert page.eval("view.popupAt") == 0
        ui.key(page, "Escape")
        assert page.eval("$('popup').hidden && input.value === '@'")

        # Filtering after whitespace and picking with Enter replaces @query with a clean reference.
        page.eval("setInput('coordinate with '); input.focus()")
        page.call("Input.insertText", {"text": "@auth"})
        page.wait_for("document.querySelectorAll('#popup .popup-session').length === 1")
        ui.key(page, "Enter")
        assert page.eval("$('popup').hidden")
        assert page.eval("input.value") == "coordinate with session:20261211-100000-aaa111 (Fix auth flow) "

        # Filtering by branch or short ID and picking with Tab also works.
        page.call("Input.insertText", {"text": "and @ccc333"})
        page.wait_for("document.querySelectorAll('#popup .popup-session').length === 1")
        ui.key(page, "Tab")
        assert page.eval("input.value") == (
            "coordinate with session:20261211-100000-aaa111 (Fix auth flow) "
            "and session:20261211-090000-ccc333 (Broken migration) "
        )
    finally:
        page.eval("view.overview = _origOverview; view.cwd = _origCwd; view.session = _origSession; "
                  "setInput(''); hidePopup()")


def test_at_session_mentions_ignore_emails_and_slash_commands(page):
    sessions = [
        {"id": "20261211-100000-aaa111", "title": "Alice notes", "updated": 100, "asked": 100,
         "project": "FreeHand", "branch": "main", "busy": False, "status": "idle", "archived": False},
    ]
    overview = {"projects": [{"name": "FreeHand", "path": "/tmp/fh", "sessions": sessions}],
                "no_project": {"name": "No project", "path": None, "sessions": []},
                "pinned": [], "recent": sessions}
    page.eval(f"""(() => {{
      window._origOverview = view.overview;
      window._origCwd = view.cwd;
      view.overview = {json.dumps(overview)};
      view.cwd = null;
      setInput("");
      input.focus();
    }})()""")
    try:
        # Email addresses must not open the @ mention popup.
        page.call("Input.insertText", {"text": "email alice@example.com"})
        assert page.eval("$('popup').hidden && view.popupItems.length === 0")

        # Slash commands at line start keep showing commands, not session mentions.
        page.eval("setInput(''); input.focus()")
        page.call("Input.insertText", {"text": "/he"})
        page.wait_for("!$('popup').hidden && view.popupItems.some(i => i.key === '/help')")
        assert page.eval("document.querySelectorAll('#popup .popup-session').length") == 0
    finally:
        page.eval("view.overview = _origOverview; view.cwd = _origCwd; setInput(''); hidePopup()")


def signed(text, sid="20261215-122257-a1dad8"):
    return f'{text}\n\n[Message from Freehand session {sid}. To reply: ~/x/child.py send {sid} "..."]'


def test_messages_from_other_sessions_fold_into_one_row_and_can_be_discarded(page, queued_session, tmp_path):
    peer = session.create(tmp_path, interactive=True).name
    session.set_title(session.sessions_dir() / peer, "Sibling triage")
    # The sidebar lists only sessions someone has written in, as every session that sends messages has been.
    (session.sessions_dir() / peer / "messages.json").write_text(json.dumps([{"time": 1, "text": "triage"}]))
    queue_text(page, "My own follow-up")
    page.eval(f"input.value={json.dumps(signed('Triage summary one', peer))}; send('queue').then(() => true)")
    page.eval(f"input.value={json.dumps(signed('Triage summary **two**', peer))}; send('queue').then(() => true)")
    page.wait_for("view.waiting.length === 3")
    assert page.eval("[...$('outbox').children].map(n => n.className)") == ["note queued", "session-messages"]
    group = "document.querySelector('#outbox .session-messages')"
    assert page.eval(f"!{group}.querySelector('details').open && {group}.querySelector('summary').textContent") == \
        "2 messages from other sessions, waiting for the model"
    assert page.eval(f"[...{group}.querySelectorAll('.link')].map(b => b.textContent)") == \
        ["discard", "discard", "show all"]
    assert page.eval(f"{group}.querySelector('.queue-preview').textContent") == "Triage summary one"
    assert page.eval("$('outbox').children[0].querySelector('.link').textContent") == "take back"
    ui.click(page, "#outbox .session-messages summary")
    # The open group must not hide the previews of the messages folded inside it.
    assert page.eval(f"{group}.querySelector('.queue-preview').checkVisibility()")
    ui.click(page, "#outbox .session-messages .from-session .link")
    page.wait_for("view.waiting.length === 2")
    assert page.eval("input.value") == ""
    assert [e["text"] for e in queued_session.state()["queued_messages"]] == \
        ["My own follow-up", signed("Triage summary **two**", peer)]
    assert page.eval(f"{group}.querySelector('details').open && {group}.querySelector('summary').textContent") == \
        "1 message from other sessions, waiting for the model"
    ui.click(page, "#outbox .session-messages > .link")
    page.wait_for("view.drawer === 'sessions' && !!document.querySelector('#drawer-body .peer')")
    assert page.eval("document.querySelector('.peer-name').textContent") == "Sibling triage"
    assert page.eval("document.querySelector('#drawer-body .peer-badge').textContent") == "S"
    assert page.eval("document.querySelector('.peer-count').textContent") == "1 message"
    assert page.eval("getComputedStyle(document.querySelector('#drawer-body .peer-badge')).backgroundColor") == \
        page.eval("getComputedStyle(document.querySelector('.peer-msg.in')).borderLeftColor")
    assert page.eval("[...document.querySelectorAll('.peer-msg')].map(n => [n.className, n.textContent])") == [
        ["peer-msg in waiting", "Received, waiting for the modelTriage summary twodiscard"]]
    assert page.eval("document.querySelector('.drawer-tabs [aria-current=true]').textContent") == "Sessions"
    page.eval("window.peerRow = view.waiting[1]")
    page.eval(f"show({{type:'user', text:{json.dumps(signed('Triage summary **two**', peer))}, queued:true, "
              f"queue_id:peerRow.dataset.id}})")
    page.wait_for("view.waiting.length === 1")
    assert page.eval("!document.querySelector('#outbox .session-messages')")
    you = "[...log.querySelectorAll('.you.from-session')].at(-1)"
    note = page.eval(f"{you}.querySelector('.sender-note').textContent")
    assert note.startswith("sent a message · ")
    assert page.eval(f"{you}.querySelector('.tag').textContent") == f"{peer[0]}Session {peer}{note}"
    page.eval("loadOverview().then(() => true)")
    assert page.eval(f"{you}.querySelector('.tag').textContent") == f"SSibling triage{note}"
    # The badge sits on the same line as the sender's name, as in the Sessions panel.
    middle = "(r => r.top + r.height / 2)({}.querySelector({!r}).getBoundingClientRect())"
    assert abs(page.eval(middle.format(you, ".peer-badge")) - page.eval(middle.format(you, ".sender-name"))) <= 1
    page.eval("showCorrespondence().then(() => true)")
    page.wait_for("!!document.querySelector('#drawer-body .peer-badge')")
    color = "getComputedStyle(document.querySelector({!r})).backgroundColor"
    panel_color = page.eval(color.format("#drawer-body .peer-badge"))
    assert page.eval(color.format(".you.from-session .peer-badge")) == panel_color
    assert page.eval(f"getComputedStyle({you}).borderLeftColor") == page.eval(color.format("#drawer-body .peer-badge"))
    assert page.eval(f"{you}.querySelector('.text').textContent") == "Triage summary two"
    assert page.eval(f"!{you}.classList.contains('open') && getComputedStyle({you}.querySelector('.text')).whiteSpace")\
        == "nowrap"
    assert not page.eval(f"{you}.querySelector('.sender-body').checkVisibility()")
    page.eval(f"{you}.click()")
    assert page.eval(f"{you}.classList.contains('open') && !{you}.querySelector('.text').checkVisibility()")
    assert page.eval(f"{you}.querySelector('.sender-body').checkVisibility()")
    assert page.eval(f"{you}.querySelector('.sender-body strong').textContent") == "two"
