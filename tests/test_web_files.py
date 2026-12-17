"""Reply links use the session's cwd and open only after a click. Native launchers are always mocked."""
from __future__ import annotations

from pathlib import Path
from html import escape
import re
import subprocess
import threading
from types import SimpleNamespace
from urllib.parse import quote

import pytest

from freehand import server, session
from repl_driver import wait_until
from test_server import Client
from test_web_math import markdown
import test_web_e2e as e2e

chrome_page = e2e.chrome_page


@pytest.fixture()
def client(tmp_path):
    c = Client(tmp_path / "project")
    session.set_trust(c.hub.cwd, True)
    try:
        yield c
    finally:
        c.close()


@pytest.fixture()
def launches(monkeypatch):
    calls = []
    real_run = subprocess.run

    def run(args, **kwargs):
        if args[0] in ("/usr/bin/open", "xdg-open", "explorer.exe"):
            calls.append((args, kwargs))
            return subprocess.CompletedProcess(args, 0)
        return real_run(args, **kwargs)

    monkeypatch.setattr(server.subprocess, "run", run)
    monkeypatch.setattr(server, "sys", SimpleNamespace(platform="darwin"))
    return calls


@pytest.mark.parametrize("destination", [
    "reports/draft_2026/review_zh.pdf", "/tmp/review.pdf", "~/notes/review.pdf",
    "file:///tmp/review.pdf", "./图/review%20zh.pdf", "review_(7).pdf", "<图/review (7 pages).pdf>",
    'review.pdf "title"', "C:/Projects/review.pdf", r"C:\Projects\review.pdf",
])
def test_local_markdown_links_have_open_and_menu_buttons(destination):
    html = markdown(f"- [中文评审稿（7页）]({destination})")
    assert 'class="file-open"' in html and 'class="file-more"' in html
    assert 'aria-haspopup="menu"' in html and "中文评审稿（7页）" in html
    assert "<a " not in html and "href=" not in html
    assert "<图/" not in html


@pytest.mark.parametrize("padding", [" ", "  ", "\t"])
@pytest.mark.parametrize("destination", [
    "/tmp/freehand-docs.a1b2c3/notes.md", "./notes.md", "<图/review (7 pages).md>",
])
def test_local_links_allow_whitespace_around_destination(padding, destination):
    for raw in (padding + destination, destination + padding, padding + destination + padding):
        html = markdown(f"[文档评估]({raw})")
        path = destination.removeprefix("<").removesuffix(">")
        assert f'data-file="{path}"' in html
        assert 'class="file-open"' in html and 'class="file-more"' in html
        assert "文档评估</button>" in html


def test_padded_destinations_keep_web_links_and_scheme_checks():
    assert 'class="web-link"' in markdown('[docs]( https://example.com/docs )')
    assert 'data-file="notes.md"' in markdown('[notes]( notes.md "Report title" )')
    for destination in ("javascript:alert(1)", "data:text/html,test", "//evil.example/file.md"):
        html = markdown(f"[bad]( {destination} )")
        assert 'data-file=' not in html and 'href=' not in html


@pytest.mark.parametrize("destination", [
    "javascript:alert(1)", "data:text/html,test", "vbscript:msgbox(1)", "//evil.example/file.pdf",
    "#anchor", "mailto:x@y.test", "shell:AppsFolder", "file:relative.txt",
])
def test_nonlocal_schemes_do_not_become_file_controls(destination):
    html = markdown(f"[link]({destination})")
    assert 'data-file=' not in html and "href=" not in html


def test_links_escape_attributes_and_keep_web_links_and_code_labels():
    html = markdown('[`review.pdf`](<figures/a "b" & c.pdf>) [web](https://example.com/a_(b))')
    assert '<code>review.pdf</code></button>' in html
    assert 'data-file="figures/a &quot;b&quot; &amp; c.pdf"' in html
    assert 'href="https://example.com/a_(b)" target="_blank" rel="noopener noreferrer"' in html
    assert 'data-file=' not in markdown('`[literal](file.pdf)`')
    assert 'data-file=' not in markdown('[bad](<$y_1$.pdf>)')
    assert 'undefined' not in markdown('\x0012\x00 [file](a.pdf)')


@pytest.mark.parametrize("href, icon", [
    ("https://pypi.org/project/rich/", "pypi.org"),
    ("https://docs.python.org/3/", "docs.python.org"),
    ("https://user@Example.COM./x", "example.com"),
    ("http://localhost:3000", None), ("http://127.0.0.1/x", None), ("http://[::1]/", None),
    ("http://192.168.1.20/", None), ("http://0x7f.1/", None), ("http://nas.local/", None),
    ("https://build.corp.example.com/", None), ("https://wiki.internal/", None), ("https://box.ts.net/", None),
    ("http://intranet/", None), ("https://site.test/", None),
])
def test_web_links_show_a_site_icon_only_for_public_hosts(href, icon):
    html = markdown(f"[docs]({href})")
    assert 'class="web-link"' in html and "data-file=" not in html
    if icon:
        assert f'src="https://www.google.com/s2/favicons?domain={icon}&amp;sz=32"' in html
        assert 'referrerpolicy="no-referrer"' in html
    else:
        assert "<img" not in html and "google" not in html and 'class="i web-icon"' in html


@pytest.mark.parametrize("href, brand", [
    ("https://github.com/openai/codex", "github"), ("https://gist.github.com/x/1", "github"),
    ("https://raw.githubusercontent.com/a/b/main/c", "github"), ("https://acme.ghe.com/a", "github"),
    ("https://gitlab.com/a/b", "gitlab"), ("https://bitbucket.org/a", "bitbucket"),
    ("https://codeberg.org/a", "codeberg"), ("https://gitea.com/a", "gitea"), ("https://gitee.com/a", "gitee"),
    ("https://git.sr.ht/~a/b", "sourcehut"),
])
def test_code_hosts_get_their_own_mark_in_the_links_colour_and_no_request(href, brand):
    html = markdown(f"[repo]({href})")
    assert f'<svg class="web-icon brand-{brand}" viewBox="0 0 24 24"' in html and 'fill="currentColor"' in html
    assert "<img" not in html and "google" not in html


def test_a_users_own_site_on_a_code_host_keeps_its_own_icon():
    assert "brand-github" not in markdown("[blog](https://someone.github.io/)")
    assert "brand-github" not in markdown("[x](https://notgithub.com/)")


def test_web_link_icon_keeps_its_first_character_and_bare_addresses_get_one_too():
    html = markdown("see https://pypi.org/a and [**x**](https://pypi.org/b) and [é](https://pypi.org/c)")
    assert html.count('class="web-icon web-favicon"') == 3
    assert ('sz=32" data-host="pypi.org" alt="" loading="lazy" referrerpolicy="no-referrer" draggable="false">'
            'https://</span>') in html
    assert 'draggable="false">é</span>' in html
    assert "<img" not in markdown("[file](notes/a.md)")


@pytest.mark.parametrize("prefix, suffix", [
    ("", ""), ("英文版： ", ""), ("中文版：", "。"), ("查看", "，"),
    ("（", "）"), ("【", "】"), ("《", "》"), ("“", "”"), ('"', '"'),
    ("(", ")."), ("[", "]"), ("**", "**"), ("~~", "~~"),
])
@pytest.mark.parametrize("href", [
    "https://github.com/microsoft/FreeHand/blob/main/README.zh-CN.md",
    "https://example.test/中文?q=one&lang=zh#section",
])
def test_bare_urls_in_chinese_prose_and_wrappers(prefix, suffix, href):
    html = markdown(prefix + href + suffix)
    assert html.count('<a ') == 1
    assert f'href="{escape(href, quote=True)}" target="_blank" rel="noopener noreferrer"' in html
    assert 'data-file=' not in html


@pytest.mark.parametrize("source, href, tail", [
    ("https://example.test/a_(b_(c)).", "https://example.test/a_(b_(c))", "."),
    ("http://[::1]:8000/path", "http://[::1]:8000/path", ""),
    ("HTTPS://example.test/path!", "HTTPS://example.test/path", "!"),
    ("https://example.test/?a=1&", "https://example.test/?a=1&", ""),
    ('https://example.test/" onclick="alert(1)', "https://example.test/", '&quot; onclick='),
    ("<https://example.test/?a=1&b=2>", "https://example.test/?a=1&b=2", ""),
])
def test_bare_urls_preserve_destinations_without_eating_prose(source, href, tail):
    html = markdown(source)
    assert html.count('<a ') == 1
    assert f'href="{escape(href, quote=True)}"' in html
    assert '</a>' + tail in html
    assert 'href="https://example.test/" onclick=' not in html


@pytest.mark.parametrize("source", [
    "`https://example.test/path`", "```text\nhttps://example.test/path\n```",
    "nothttps://example.test/path", "javascript:alert(1)", "data:text/html,test",
])
def test_bare_url_detection_leaves_code_and_non_web_text_alone(source):
    assert '<a ' not in markdown(source)


def test_bare_urls_do_not_swallow_adjacent_inline_markup_or_nest_links():
    html = markdown("https://example.test/a`code` [https://label.test](https://target.test) "
                    "https://example.test/b $x^2$")
    assert html.count('<a ') == 3
    assert 'href="https://example.test/a"' in html
    assert '</a><code>code</code>' in html
    assert 'href="https://label.test"' not in html
    assert '<math ' in html


@pytest.mark.parametrize("no_project", [False, True])
def test_files_resolve_against_current_workdir_and_survive_reload(client, tmp_path, no_project):
    sid = client.request("/api/sessions", {"project": None} if no_project else {})[1]["id"]
    c = client.hub.controller(sid)
    cwd = Path(c.agent.cfg["workdir"])
    name = "图 (7 pages) & '中文'.pdf"
    file = cwd / name
    file.write_bytes(b"%PDF-1.4\nexample")
    for raw in (name, quote(name), str(file), file.as_uri()):
        status, info = client.request(f"/api/sessions/{sid}/file-info?path=" + quote(raw, safe=""))
        assert status == 200 and info["path"] == str(file.resolve()) and info["can_open"]
    # Nothing here depends on a live conversation/controller (old saved replies work, too).
    client.hub.controllers.pop(sid)
    headers, body = client.raw(f"/api/sessions/{sid}/download?path=" + quote(name))
    assert body == file.read_bytes()
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Content-Disposition"].startswith("attachment;")
    assert "filename*=UTF-8''" + quote(name, safe="") in headers["Content-Disposition"]
    assert "sandbox" in headers["Content-Security-Policy"] and headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Cache-Control"] == "no-store"
    # Edited session workdir wins over metadata cwd.
    other = tmp_path / "changed-cwd"
    other.mkdir()
    (other / name).write_bytes(b"different file")
    client.hub.controller(sid).agent.cfg["workdir"] = str(other)
    assert client.raw(f"/api/sessions/{sid}/download?path=" + quote(name))[1] == b"different file"


def test_invalid_missing_outside_and_symlink_paths_are_refused(client, launches):
    sid = client.request("/api/sessions", {})[1]["id"]
    cwd = client.hub.cwd
    (cwd / "escape.pdf").symlink_to("/etc/hosts")
    invalid = ["missing.pdf", "escape.pdf", "/etc/hosts", "../../../../../../etc/hosts", "file://remote/etc/hosts",
               "//remote/etc/hosts", "https://example.com/a.pdf", "\x00a.pdf", "a%00.pdf", "file://[bad/a.pdf", ""]
    for path in invalid:
        query = quote(path, safe="")
        for route in ("file-info", "download"):
            assert client.request(f"/api/sessions/{sid}/{route}?path={query}")[0] in (400, 404)
        assert client.request(f"/api/sessions/{sid}/file-action", {"path": path, "action": "open"})[0] in (400, 404)
    assert not launches


def test_native_actions_are_authenticated_post_only_and_use_argv(client, launches):
    sid = client.request("/api/sessions", {})[1]["id"]
    file = client.hub.cwd / "a ; $(touch nope) '中文'.pdf"
    file.write_bytes(b"%PDF-1.4")
    endpoint = f"/api/sessions/{sid}/file-action"
    body = {"path": file.name, "action": "open"}
    assert client.request(endpoint, body, token=False)[0] == 403
    assert client.request(endpoint, body, headers={"Origin": "https://other.example"})[0] == 403
    assert client.request(endpoint + "?path=" + quote(file.name))[0] == 404
    client.request(f"/api/sessions/{sid}/file-info?path=" + quote(file.name))
    client.raw(f"/api/sessions/{sid}/download?path=" + quote(file.name))
    assert not launches
    for action, extra in [("open", []), ("preview", ["-a", "Preview"]), ("reveal", ["-R"])]:
        assert client.request(endpoint, {**body, "action": action}) == (200, {"ok": True})
        args, kwargs = launches[-1]
        assert args == ["/usr/bin/open", *extra, str(file)]
        assert not kwargs.get("shell") and kwargs["timeout"] == 10
    assert client.request(endpoint, {**body, "action": "run"})[0] == 400
    assert len(launches) == 3


def test_programs_cannot_be_opened_and_html_downloads_cannot_execute(client, launches, monkeypatch):
    sid = client.request("/api/sessions", {})[1]["id"]
    at = f"/api/sessions/{sid}"
    for name in ("run.sh", "run.command", "evil.app", "evil.desktop", "evil.html", "macro.docm", "exec.pdf"):
        path = client.hub.cwd / name
        path.write_text("<script>alert(1)</script>")
        if name == "exec.pdf":
            path.chmod(0o755)
        info = client.request(at + "/file-info?path=" + name)[1]
        assert not info["can_open"] and not info["can_preview"]
        assert client.request(at + "/file-action", {"path": name, "action": "open"})[0] == 415
        assert client.request(at + "/file-action", {"path": name, "action": "preview"})[0] == 415
        headers, body = client.raw(at + "/download?path=" + name)
        assert body == path.read_bytes()
        assert headers["Content-Type"] == "application/octet-stream"
        assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert not launches
    assert client.request(at + "/file-action", {"path": "run.sh", "action": "reveal"})[0] == 200
    monkeypatch.setattr(server, "DOWNLOAD_MAX", 1)
    assert client.request(at + "/download?path=evil.html")[0] == 413


def test_native_failures_and_linux_fallback(client, launches, monkeypatch):
    sid = client.request("/api/sessions", {})[1]["id"]
    file = client.hub.cwd / "review.pdf"
    file.touch()
    at = f"/api/sessions/{sid}/file-action"
    monkeypatch.setattr(server, "sys", SimpleNamespace(platform="linux"))
    assert client.request(at, {"path": file.name, "action": "open"})[0] == 200
    assert launches[-1][0] == ["xdg-open", str(file)]
    assert client.request(at, {"path": file.name, "action": "reveal"})[0] == 200
    assert launches[-1][0] == ["xdg-open", str(file.parent)]
    assert client.request(at, {"path": file.name, "action": "preview"})[0] == 415
    for error in (OSError("no opener"), subprocess.TimeoutExpired("xdg-open", 10)):
        def fail(*args, **kwargs):
            raise error
        monkeypatch.setattr(server.subprocess, "run", fail)
        assert client.request(at, {"path": file.name, "action": "open"})[0] == 409
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1))
    assert client.request(at, {"path": file.name, "action": "open"})[0] == 409


@pytest.mark.parametrize("desktop", [False, True])
def test_file_links_in_saved_and_streaming_replies(chrome_page, tmp_path, launches, desktop):
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        c = hub.create(None)
        (c.cwd / "评审稿 (7 pages).pdf").write_bytes(b"%PDF-1.4")
        raw = "先看效果：\n- [中文评审稿（7页）](<评审稿 (7 pages).pdf>)"
        c.agent.journal("user", text="Review this document")
        c.agent.journal("assistant", text=raw)
        c.mine()  # Fixture setup is not an external edit that should redraw the page during a click.
        if desktop:
            chrome_page.call("Page.addScriptToEvaluateOnNewDocument", {"source": """
                window.freehandDesktop = {platform: 'darwin', lastFolder: async () => null,
                  rememberFolder: () => {}, onCommand: () => {}, attention: () => {}};
            """})
        chrome_page.navigate(server.address(httpd, hub))
        chrome_page.wait_for("Boolean(view.overview)")
        chrome_page.eval(f"openSession({c.dir.name!r})")
        chrome_page.wait_for("Boolean(log.querySelector('.file-open'))")
        assert chrome_page.eval("view.cwd") is None
        assert not launches
        chrome_page.eval("log.querySelector('.file-open').click()")
        chrome_page.wait_for("view.drawer === 'files' && Boolean(document.querySelector('.preview-pdf'))")
        assert not launches
        chrome_page.eval("log.querySelector('.file-more').click()")
        chrome_page.wait_for("Boolean(document.querySelector('.pop'))")
        chrome_page.eval("[...document.querySelectorAll('.pop button')]"
                         ".find(b => b.textContent === 'Open with default app').click()")
        wait_until(lambda: len(launches) == 1, what="explicit default application request")
        assert launches[-1][0] == ["/usr/bin/open", str(c.cwd / "评审稿 (7 pages).pdf")]
        chrome_page.eval("log.querySelector('.file-more').click()")
        chrome_page.wait_for("Boolean(document.querySelector('.pop'))")
        menu = chrome_page.eval("document.querySelector('.pop').textContent")
        assert all(label in menu for label in ["Open in Preview", "Show in Finder", "Download", "Copy path"])
        chrome_page.eval("[...document.querySelectorAll('.pop button')].find(b => b.textContent === 'Open in Preview')"
                         ".click()")
        wait_until(lambda: len(launches) == 2, what="Preview request")
        assert launches[-1][0][1:3] == ["-a", "Preview"]
        chrome_page.eval("log.querySelector('.file-open').dispatchEvent(new MouseEvent('contextmenu', "
                         "{bubbles: true, cancelable: true}))")
        chrome_page.wait_for("Boolean(document.querySelector('.pop'))")
        chrome_page.eval("[...document.querySelectorAll('.pop button')].find(b => b.textContent === 'Show in Finder')"
                         ".click()")
        wait_until(lambda: len(launches) == 3, what="Finder request")
        assert launches[-1][0][1] == "-R"
        downloads = tmp_path / "downloads"
        downloads.mkdir()
        chrome_page.call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(downloads)})
        chrome_page.eval("log.querySelector('.file-more').click()")
        chrome_page.wait_for("Boolean(document.querySelector('.pop'))")
        chrome_page.eval("[...document.querySelectorAll('.pop button')].find(b => b.textContent === 'Download')"
                         ".click()")
        saved = downloads / "评审稿 (7 pages).pdf"
        # Chrome can create the final filename before writing the downloaded bytes.
        wait_until(lambda: saved.is_file() and saved.stat().st_size == len(b"%PDF-1.4"),
                   what="complete PDF download")
        assert saved.read_bytes() == b"%PDF-1.4"
        chrome_page.eval("navigator.clipboard.writeText = async text => { window.copiedPath = text; }; "
                         "log.querySelector('.file-more').click()")
        chrome_page.wait_for("Boolean(document.querySelector('.pop'))")
        chrome_page.eval("[...document.querySelectorAll('.pop button')].find(b => b.textContent === 'Copy path')"
                         ".click()")
        assert chrome_page.eval("window.copiedPath") == str(c.cwd / "评审稿 (7 pages).pdf")
        # Event delegation also handles DOM replaced during streaming, without attaching listeners to each link.
        chrome_page.eval("(() => { const n = log.querySelector('.say'); "
                         "view.text = paced(n, (raw) => renderMarkdown(n, raw), () => {}); "
                         "feed(view.text, '[English](<评审稿 (7 pages).pdf>)'); })()")
        chrome_page.wait_for("log.querySelector('.file-open')?.textContent === 'English'")
        before = len(launches)
        chrome_page.eval("closeDrawer(); log.querySelector('.file-open').focus()")
        assert chrome_page.eval("document.activeElement.className") == "file-open"
        chrome_page.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter",
                                                  "windowsVirtualKeyCode": 13, "text": "\r"})
        chrome_page.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter",
                                                  "windowsVirtualKeyCode": 13})
        chrome_page.wait_for("view.drawer === 'files' && !$('drawer').hidden")
        assert len(launches) == before
        chrome_page.eval("view.text = null; window.beforeReload = true")
        chrome_page.call("Page.reload")
        chrome_page.wait_for("!window.beforeReload && Boolean(document.querySelector('.file-open'))")
        assert chrome_page.eval("document.querySelector('.file-open').textContent") == "中文评审稿（7页）"
        (c.cwd / "评审稿 (7 pages).pdf").unlink()
        chrome_page.eval("log.querySelector('.file-open').click()")
        chrome_page.wait_for("document.querySelector('.preview-error')?.textContent.includes('no longer exists')")
        assert not chrome_page.exceptions
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_site_icon_that_fails_becomes_the_globe_and_stays_one(chrome_page, tmp_path):
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        chrome_page.navigate(server.address(httpd, hub))
        chrome_page.wait_for("typeof markdown === 'function' && typeof faviconFailed === 'object'")
        # an image that cannot decode stands in for an offline or blocked icon service
        chrome_page.eval("""(() => {
          const box = document.createElement('div'); box.id = 'favicon-box';
          box.innerHTML = markdown('[docs](https://pypi.org/a)');
          document.body.append(box);
          box.querySelector('img.web-favicon').src = 'data:image/png;base64,AAAA';
        })()""")
        chrome_page.wait_for("Boolean(document.querySelector('#favicon-box svg.web-icon'))")
        assert chrome_page.eval("document.querySelector('#favicon-box img') === null")
        assert chrome_page.eval("faviconFailed.has('pypi.org') && !markdown('[r](https://pypi.org/b)')"
                                ".includes('<img')")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_page_may_load_site_icons_and_nothing_else_remote(tmp_path):
    c = Client(tmp_path / "project")
    try:
        policy = c.raw("/")[0]["Content-Security-Policy"]
    finally:
        c.close()
    assert "img-src 'self' data: blob: https://www.google.com https://*.gstatic.com;" in policy
    assert "default-src 'self';" in policy


def test_streaming_markdown_table_row_never_pops_out_or_changes_column_count():
    header = "| Model | Score | Speed |\n| --- | --- | --- |\n"
    row = "| Claude | 94.2 | fast |"
    for n in range(1, len(row) + 1):
        html = markdown(header + row[:n])
        assert "<p>" not in html, f"row popped out into <p> at prefix {row[:n]!r}: {html}"
        tbody = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        assert tbody.count("<td>") == 3, f"expected 3 cells at prefix {row[:n]!r}: {tbody}"


def test_a_table_indented_under_a_list_item_is_a_table_in_that_item():
    html = markdown("- **Runs:**\n  | Run | FoM |\n  |---|---|\n  | `a1` | 0.6 |\n  | `b2` | 0.7 |\n- Next")
    assert "|" not in html
    assert re.search(r"<li><strong>Runs:</strong><div class=\"table\"><table><thead><tr><th>Run</th><th>FoM</th>"
                     r".*<td><code>b2</code></td><td>0.7</td></tr></tbody></table></div></li><li>Next</li>", html)


def test_svg_code_block_renders_sandboxed_img_preview_with_source_toggle():
    html = markdown("```svg\n<svg viewBox=\"0 0 10 10\"><circle cx=\"5\" cy=\"5\" r=\"4\"/></svg>\n```")
    assert 'class="code svg-block show-preview"' in html
    assert 'data-preview' in html
    assert 'src="data:image/svg+xml;charset=utf-8,' in html
    # Incomplete streaming SVG stays in source mode until </svg> arrives
    partial = markdown("```svg\n<svg viewBox=\"0 0 10 10\"><circle cx=\"5\"")
    assert "svg-block" not in partial


@pytest.mark.parametrize("source, expected_file, expected_text, tail", [
    ("src/freehand/web/md.js", "src/freehand/web/md.js", "src/freehand/web/md.js", ""),
    ("See src/freehand/server.py:125.", "src/freehand/server.py", "src/freehand/server.py:125", "."),
    ("At src/freehand/server.py:125:10!", "src/freehand/server.py", "src/freehand/server.py:125:10", "!"),
    ("Check src/freehand/server.py#L125-L140,", "src/freehand/server.py", "src/freehand/server.py#L125-L140", ","),
    ("/tmp/review.pdf", "/tmp/review.pdf", "/tmp/review.pdf", ""),
    ("~/notes/todo.md", "~/notes/todo.md", "~/notes/todo.md", ""),
    ("./notes.md", "./notes.md", "./notes.md", ""),
    ("../README.md", "../README.md", "../README.md", ""),
    ("file:///tmp/review.pdf", "file:///tmp/review.pdf", "file:///tmp/review.pdf", ""),
    (r"C:\Projects\review.pdf", r"C:\Projects\review.pdf", r"C:\Projects\review.pdf", ""),
    ("C:/Projects/review.pdf", "C:/Projects/review.pdf", "C:/Projects/review.pdf", ""),
    ("(src/review_(7).pdf).", "src/review_(7).pdf", "src/review_(7).pdf", ")."),
    ("查看/tmp/report.pdf。", "/tmp/report.pdf", "/tmp/report.pdf", "。"),
    ("查看src/app.py，", "src/app.py", "src/app.py", "，"),
    ("./Makefile", "./Makefile", "./Makefile", ""),
    ("docker/Dockerfile", "docker/Dockerfile", "docker/Dockerfile", ""),
    ("./.gitignore", "./.gitignore", "./.gitignore", ""),
    ("app/.env.local", "app/.env.local", "app/.env.local", ""),
])
def test_bare_local_file_paths_become_file_controls(source, expected_file, expected_text, tail):
    html = markdown(source)
    assert html.count('class="file-open"') == 1
    assert f'data-file="{expected_file}"' in html
    assert f'{expected_text}</button>' in html
    assert 'class="file-more"' in html
    if tail:
        assert f'</span>{tail}' in html


@pytest.mark.parametrize("source, expected_file, expected_code", [
    ("`src/freehand/web/md.js`", "src/freehand/web/md.js", "src/freehand/web/md.js"),
    ("`src/freehand/server.py:125`", "src/freehand/server.py", "src/freehand/server.py:125"),
    ("`/tmp/report.pdf`", "/tmp/report.pdf", "/tmp/report.pdf"),
    ("`README.md`", "README.md", "README.md"),
    ("`server.py:42`", "server.py", "server.py:42"),
    ("`Makefile`", "Makefile", "Makefile"),
    ("`.gitignore`", ".gitignore", ".gitignore"),
    ("[md.js:844](src/freehand/web/md.js:844)", "src/freehand/web/md.js", None),
    ("[server.py:42](server.py:42)", "server.py", None),
])
def test_inline_code_and_line_loc_file_paths_become_file_controls(source, expected_file, expected_code):
    html = markdown(source)
    assert html.count('class="file-open"') == 1
    assert f'data-file="{expected_file}"' in html
    if expected_code is not None:
        assert f'<code>{expected_code}</code></button>' in html


@pytest.mark.parametrize("source", [
    "//evil.example/file.md",
    "file:relative.txt",
    "github.com/org/repo/blob/main/file.py",
    "example.com/index.html",
    "Built with Node.js and Next.js.",
    "Use and/or, yes/no, text/html, application/json, v1.0/v2.0, 1/2.5.",
    "GET /api/sessions/123/file-preview",
    "Directory src/freehand/web has files.",
    "`console.log`",
    "`window.location`",
    "`os.path`",
    "`pytest tests/test_web_files.py`",
    "`https://example.test/a.py`",
    "`tel:123456`",
    "[call](tel:123456)",
    "```text\nsrc/freehand/web/md.js\n/tmp/report.pdf\n```",
])
def test_non_file_paths_and_code_expressions_stay_plain(source):
    assert "data-file=" not in markdown(source)


def test_clicking_printed_local_file_paths_opens_built_in_viewer(chrome_page, tmp_path):
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        c = hub.create(None)
        (c.cwd / "src").mkdir()
        hello = c.cwd / "src" / "hello.py"
        hello.write_text("def greet():\n    return 'hi from hello'\n")
        (c.cwd / "notes.md").write_text("# Notes\n\nBuilt-in viewer works.\n")
        raw = f"Updated src/hello.py:2, `notes.md`, and {hello}."
        c.agent.journal("user", text="Show me the files")
        c.agent.journal("assistant", text=raw)
        c.mine()
        chrome_page.navigate(server.address(httpd, hub))
        chrome_page.wait_for("Boolean(view.overview)")
        chrome_page.eval(f"openSession({c.dir.name!r})")
        chrome_page.wait_for("log.querySelectorAll('.file-open').length === 3")
        chrome_page.eval("log.querySelectorAll('.file-open')[0].click()")
        chrome_page.wait_for("view.drawer === 'files' && document.body.textContent.includes('hi from hello')")
        chrome_page.eval("log.querySelectorAll('.file-open')[1].click()")
        chrome_page.wait_for("document.body.textContent.includes('Built-in viewer works.')")
        chrome_page.eval("log.querySelectorAll('.file-open')[2].click()")
        chrome_page.wait_for("document.body.textContent.includes('hi from hello')")
        assert not chrome_page.exceptions
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_post_file_preview_reads_outside_files_readonly_and_blocks_auth_json(client, tmp_path, monkeypatch):
    monkeypatch.setattr(server.tempfile, "gettempdir", lambda: str(tmp_path / "isolated-tmp"))
    sid = client.request("/api/sessions", {})[1]["id"]
    outside_dir = tmp_path / "external"
    outside_dir.mkdir()
    outside_md = outside_dir / "CLAUDE.md"
    outside_md.write_text("# User instructions\n\nOutside workdir.\n")
    outside_html = outside_dir / "page.html"
    outside_html.write_text("<h1>Hello</h1>")
    endpoint = f"/api/sessions/{sid}/file-preview"
    # Requires auth token and valid origin.
    assert client.request(endpoint, {"path": str(outside_md)}, token=False)[0] == 403
    assert client.request(endpoint, {"path": str(outside_md)}, headers={"Origin": "https://other.example"})[0] == 403
    # GET preview, info, download, and native actions remain scoped to session roots.
    assert client.request(endpoint + "?path=" + quote(str(outside_md), safe=""))[0] == 404
    assert client.request(f"/api/sessions/{sid}/file-info?path=" + quote(str(outside_md), safe=""))[0] == 404
    assert client.request(f"/api/sessions/{sid}/download?path=" + quote(str(outside_md), safe=""))[0] == 404
    assert client.request(f"/api/sessions/{sid}/file-action", {"path": str(outside_md), "action": "open"})[0] == 404
    # Authenticated POST preview reads outside text/markdown files read-only.
    status, data = client.request(endpoint, {"path": str(outside_md)})
    assert status == 200 and data["kind"] == "text" and "Outside workdir." in data["text"]
    assert not data["can_open"] and not data["can_browse"] and not data["can_edit"] and not data["can_preview"]
    # Outside HTML files render as plain source text without starting an HTML preview server.
    status, html_data = client.request(endpoint, {"path": str(outside_html)})
    assert status == 200 and html_data["kind"] == "text" and "preview_url" not in html_data
    assert not html_data["can_browse"] and not html_data["can_edit"]
    # Freehand auth.json and web.json are always refused, including via different case or hard links.
    fh_home = tmp_path / "fh-home"
    fh_home.mkdir()
    auth_file = fh_home / "auth.json"
    auth_file.write_text('{"accounts": {}}')
    web_file = fh_home / "web.json"
    web_file.write_text('{"token": "secret"}')
    hardlink = outside_dir / "copy.json"
    hardlink.hardlink_to(auth_file)
    monkeypatch.setenv("FREEHAND_HOME", str(fh_home))
    for secret in (auth_file, fh_home / "AUTH.JSON", web_file, fh_home / "WEB.JSON", hardlink):
        assert client.request(endpoint, {"path": str(secret)})[0] == 404
    # Well-known user secret files are refused even if the session workdir is HOME.
    fake_home = tmp_path / "user-home"
    (fake_home / ".ssh").mkdir(parents=True)
    ssh_key = fake_home / ".ssh" / "id_ed25519"
    ssh_key.write_text("PRIVATE KEY")
    (fake_home / ".aws").mkdir()
    aws_creds = fake_home / ".aws" / "credentials"
    aws_creds.write_text("[default]\naws_secret_access_key=x\n")
    (fake_home / ".kube").mkdir()
    kube_cfg = fake_home / ".kube" / "config"
    kube_cfg.write_text("apiVersion: v1\n")
    (fake_home / ".codex").mkdir()
    codex_auth = fake_home / ".codex" / "auth.json"
    codex_auth.write_text('{"token": "x"}')
    monkeypatch.setenv("HOME", str(fake_home))
    for secret in (ssh_key, aws_creds, kube_cfg, codex_auth):
        assert client.request(endpoint, {"path": str(secret)})[0] == 404
    client.hub.controller(sid).agent.cfg["workdir"] = str(fake_home)
    assert client.request(endpoint + "?path=" + quote(str(ssh_key), safe=""))[0] == 404
    assert client.request(endpoint, {"path": str(ssh_key)})[0] == 404


def test_clicking_outside_local_file_path_opens_built_in_viewer(chrome_page, tmp_path, monkeypatch):
    monkeypatch.setattr(server.tempfile, "gettempdir", lambda: str(tmp_path / "isolated-tmp"))
    outside_dir = tmp_path / "external"
    outside_dir.mkdir()
    claude_md = outside_dir / "CLAUDE.md"
    claude_md.write_text("# Personal CLAUDE.md\n\nLoaded from outside workdir.\n")
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    httpd, hub = server.make_server(project_dir, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        c = hub.create(None)
        c.agent.journal("user", text="where is my CLAUDE.md?")
        c.agent.journal("assistant", text=f"Your file is at `{claude_md}`.")
        c.mine()
        chrome_page.navigate(server.address(httpd, hub))
        chrome_page.wait_for("Boolean(view.overview)")
        chrome_page.eval(f"openSession({c.dir.name!r})")
        chrome_page.wait_for("Boolean(log.querySelector('.file-open'))")
        chrome_page.eval("log.querySelector('.file-open').click()")
        chrome_page.wait_for(
            "view.drawer === 'files' && document.body.textContent.includes('Loaded from outside workdir.')")
        assert not chrome_page.exceptions
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_relative_link_falls_back_to_a_unique_file_in_the_session_folder(client):
    sid = client.request("/api/sessions", {})[1]["id"]
    session_dir = client.hub.controller(sid).dir
    (session_dir / "deck").mkdir()
    (session_dir / "deck" / "notes.md").write_text("# Deck notes\n")
    (session_dir / "log" / "outputs").mkdir(parents=True, exist_ok=True)
    (session_dir / "log" / "outputs" / "notes.md").write_text("# Command output copy\n")
    endpoint = f"/api/sessions/{sid}/file-preview"
    status, data = client.request(endpoint, {"path": "notes.md"})
    assert status == 200 and "Deck notes" in data["text"]
    assert data["path"] == str((session_dir / "deck" / "notes.md").resolve())
    # The working directory still wins when the file exists there.
    (client.hub.cwd / "notes.md").write_text("# Project notes\n")
    assert "Project notes" in client.request(endpoint, {"path": "notes.md"})[1]["text"]
    # Ambiguous names are not guessed.
    (client.hub.cwd / "notes.md").unlink()
    (session_dir / "other").mkdir()
    (session_dir / "other" / "notes.md").write_text("# Other\n")
    assert client.request(endpoint, {"path": "notes.md"})[0] == 404
    assert client.request(endpoint, {"path": "../notes.md"})[0] == 404


def test_elided_or_bare_link_resolves_to_a_unique_file_in_the_session_folder_or_workdir(client):
    sid = client.request("/api/sessions", {})[1]["id"]
    session_dir = client.hub.controller(sid).dir
    (session_dir / "deck").mkdir()
    pdf = session_dir / "deck" / "weekly.pdf"
    pdf.write_bytes(b"%PDF-1.4 deck")
    page = client.hub.cwd / "docs" / "updates" / "weekly.html"
    page.parent.mkdir(parents=True)
    page.write_text("<h1>Deck</h1>")
    endpoint = f"/api/sessions/{sid}/file-preview"

    def resolved(path):
        status, data = client.request(endpoint, {"path": path})
        return data.get("path") if status == 200 else status

    for elided in ("…/deck/weekly.pdf", ".../deck/weekly.pdf", f"…/{session_dir.name}/deck/weekly.pdf"):
        assert resolved(elided) == str(pdf.resolve())
    assert resolved("weekly.html") == str(page.resolve())
    assert resolved("…/updates/weekly.html") == str(page.resolve())
    # Only the trailing parts must match, in order, and nothing outside the two roots is searched.
    assert resolved("…/other/weekly.pdf") == 404
    assert resolved("…/../weekly.pdf") == 404
    assert resolved("deck/…/weekly.pdf") == 404
    # A name found in both roots is ambiguous.
    (client.hub.cwd / "docs" / "weekly.pdf").write_bytes(b"%PDF-1.4 other")
    assert resolved("weekly.pdf") == 404
