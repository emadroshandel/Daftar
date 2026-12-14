"""Browser end-to-end test of the recorder page (Playwright + Chrome, fake microphone, fake Whisper/LLM).
Run:  python tests/e2e_ui.py [path/to/axe.min.js]      (axe audit is skipped if the file is missing)"""
import json, os, shutil, sys, tempfile, threading, time, zipfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).parent))
import uvicorn
from playwright.sync_api import sync_playwright

from daftar.agent import Agent
from daftar.config import Config, Project
from daftar.server import create_app
from test_pipeline import FakeLLM, FakeSTT

PORT = 8791
OUT = Path(os.environ.get("E2E_OUT", "/tmp/e2e")); OUT.mkdir(parents=True, exist_ok=True)
AXE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/axe.min.js")
results: list[tuple[str, bool, str]] = []
def check(name, ok, info=""): results.append((name, bool(ok), info)); print(("PASS " if ok else "FAIL ") + name, info)

# ---------- server with fake engines and some history for the charts
data = Path(tempfile.mkdtemp(prefix="daftar-e2e-"))
cfg = Config(data_dir=data); cfg.projects = [Project("Project Alpha", ["PA"])]
class SwitchLLM(FakeLLM):
    """Diary for plain text, project update when the text mentions PA."""
    def chat_json(self, system, user, schema):
        if "PA" in user or "Alpha" in user:
            self.analysis = {"kind": "project", "project": "PA", "version": "2.1", "component": "firmware",
                             "title": "Heartbeat and power", "language": "en",
                             "items": [{"type": "added", "text": "CAN heartbeat every 500 ms"},
                                       {"type": "fixed", "text": "e-paper ghosting"},
                                       {"type": "todo", "text": "test at -20 °C"}]}
        else:
            self.analysis = {"kind": "diary", "title": "قدم زدن کنار ساحل", "language": "fa", "tags": ["life"]}
        return super().chat_json(system, user, schema)
agent = Agent(cfg, stt=FakeSTT("امروز عصر کنار ساحل قدم زدم.", "fa"), llm=SwitchLLM())
# history: a few back-dated notes so the activity chart has bars
for i, d in enumerate([1, 1, 3, 6, 9, 14]):
    e = agent.process_text("PA added something" if i % 2 else "a quiet day", mode="auto")
    e["created"] = (datetime.now().astimezone() - timedelta(days=d)).isoformat(timespec="seconds")
    agent.store.save_entry(e)
threading.Thread(target=lambda: uvicorn.run(create_app(agent), port=PORT, log_level="error"), daemon=True).start()
time.sleep(1.5)
URL = f"http://127.0.0.1:{PORT}/"

def wait_status(page, timeout=15000):
    page.wait_for_function("() => !document.getElementById('result').hidden && document.getElementById('status').textContent.startsWith('Saved')", timeout=timeout)

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=shutil.which("google-chrome") or None, args=[
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--enable-unsafe-swiftshader",
        "--use-angle=swiftshader", "--ignore-gpu-blocklist"])
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
    ctx.grant_permissions(["microphone"], origin=URL.rstrip("/"))
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))

    page.goto(URL); page.wait_for_load_state("networkidle")
    page.wait_for_function("() => document.getElementById('server').classList.contains('ok')", timeout=5000)
    check("page loads, server pill shows connected", True)
    check("three.js orb created (WebGL available)", not page.locator(".orb-wrap.no-webgl").count())

    # --- keyboard: skip link is first, and jumps to the recorder
    page.keyboard.press("Tab")
    check("first Tab lands on the skip link", page.evaluate("document.activeElement.className") == "skip-link")
    page.keyboard.press("Enter")
    check("skip link moves focus to the recorder", page.evaluate("document.activeElement.id") == "recorder")

    # --- record with the fake microphone, Word copy ON
    page.check("#word-rec")
    page.click("#rec")
    page.wait_for_timeout(1800)
    check("record button reports pressed state", page.get_attribute("#rec", "aria-pressed") == "true")
    check("level meter moves while recording", page.evaluate("parseFloat(document.getElementById('meter-bar').style.width) > 0"))
    page.screenshot(path=str(OUT / "01_recording.png"))
    page.click("#rec")
    wait_status(page)
    check("recording transcribed and saved", "قدم زدن" in page.inner_text("#result"))
    link = page.locator("#result a.download")
    check("Word download link shown when checkbox ticked", link.count() == 1 and link.first.inner_text().endswith(".docx"))
    with page.expect_download() as dl:
        link.first.click()
    path = dl.value.path()
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode()
    check("downloaded .docx contains the Farsi text, right-to-left", "کنار ساحل" in xml and "<w:bidi" in xml)
    page.screenshot(path=str(OUT / "02_result_word.png"))

    # --- typed project note, Word OFF
    page.uncheck("#word-rec")
    page.fill("#typed", "PA firmware: added CAN heartbeat")
    page.click("#sendText")
    page.wait_for_function("() => document.getElementById('result').innerText.includes('CAN heartbeat')", timeout=15000)
    check("typed project note saved with change items", "CAN heartbeat" in page.inner_text("#result"))
    check("no Word link when checkbox unticked", page.locator("#result a.download").count() == 0)
    check("checkbox choice remembered after reload", (page.reload(), page.wait_for_load_state("networkidle"), page.is_checked("#word-rec"))[2] is False)

    # --- tabs with the keyboard
    page.focus("#tab-recent"); page.keyboard.press("ArrowRight")
    check("ArrowRight moves to Projects tab", page.get_attribute("#tab-projects", "aria-selected") == "true"
          and page.evaluate("document.activeElement.id") == "tab-projects" and page.is_visible("#panel-projects"))
    page.locator(".word-rel").first.check()
    page.fill("#rv0", "2.1")
    page.click("[data-release='0']")
    page.wait_for_function("() => document.querySelector('#output pre.md')", timeout=15000)
    out_links = page.locator("#output a.download")
    check("release notes built, Word + Markdown downloads offered",
          out_links.count() == 2 and out_links.first.inner_text().endswith(".docx"))
    page.screenshot(path=str(OUT / "03_release.png"), full_page=True)

    # --- insights
    page.click("#tab-insights")
    page.wait_for_selector("#activity-chart svg .layer rect", state="attached"); page.wait_for_timeout(700)
    bars = page.evaluate("[...document.querySelectorAll('#activity-chart .layer rect')].filter(r => +r.getAttribute('height') > 0).length")
    check("activity chart draws bars for days with notes", bars >= 5, f"{bars} bars")
    page.focus("#activity-chart svg"); page.keyboard.press("ArrowLeft")
    txt = page.inner_text("#activity-readout")
    check("arrow keys read a day out loud (live region)", ":" in txt and "diary" in txt, txt)
    check("change-type chart for the project", page.locator("#types-chart rect.bar").count() >= 3)
    check("data table alternative present", page.locator("#activity-table table tbody tr").count() >= 4)
    page.screenshot(path=str(OUT / "04_insights.png"), full_page=True)

    # --- summary with Word
    page.click("#tab-summary"); page.check("#word-sum"); page.click("#sum-btn")
    page.wait_for_function("() => document.querySelector('#output pre.md')", timeout=15000)
    check("diary summary with Word copy", page.locator("#output a.download").first.inner_text().endswith(".docx"))

    # --- accessibility audit (axe-core, WCAG 2.x A/AA) in each tab
    if AXE.exists():
        all_v = {}
        for tab in ["recent", "projects", "insights", "summary"]:
            page.click(f"#tab-{tab}"); page.wait_for_timeout(500)
            page.add_script_tag(path=str(AXE))
            res = page.evaluate("""async () => (await axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a','wcag2aa','wcag21aa','wcag22aa']}})).violations
                .map(v => ({id: v.id, impact: v.impact, n: v.nodes.length, help: v.help, t: v.nodes.slice(0,2).map(n => n.target.join(' '))}))""")
            for v in res: all_v.setdefault(v["id"], v)
        (OUT / "axe.json").write_text(json.dumps(all_v, indent=1, ensure_ascii=False))
        check("axe: no WCAG A/AA violations", not all_v, "; ".join(f"{k}({v['n']}): {v['help']} {v['t']}" for k, v in all_v.items()))

    # --- dark mode, reduced motion, phone width
    for scheme in ["dark", "light"]:
        page.emulate_media(color_scheme=scheme, reduced_motion="reduce")
        page.set_viewport_size({"width": 390, "height": 900}); page.click("#tab-recent"); page.wait_for_timeout(400)
        page.screenshot(path=str(OUT / f"05_phone_{scheme}.png"), full_page=True)
        page.set_viewport_size({"width": 1280, "height": 900}); page.wait_for_timeout(300)
        page.screenshot(path=str(OUT / f"06_desktop_{scheme}.png"))
    if AXE.exists():
        page.emulate_media(color_scheme="dark")
        page.add_script_tag(path=str(AXE))
        dark = page.evaluate("async () => (await axe.run(document, {runOnly: {type:'rule', values:['color-contrast']}})).violations.map(v => v.nodes.map(n => n.target.join(' ')+': '+n.any[0]?.message))")
        check("axe: contrast OK in dark mode", not dark, str(dark)[:400])

    check("no JavaScript errors in the console", not errors, " | ".join(errors[:5]))
    browser.close()

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
shutil.rmtree(data, ignore_errors=True)
sys.exit(1 if failed else 0)
