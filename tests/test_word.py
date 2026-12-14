"""Word export: .docx files are created on request, Farsi paragraphs are right-to-left, downloads are safe."""
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from daftar.agent import Agent
from daftar.export import is_rtl, markdown_to_docx
from daftar.server import create_app
from test_pipeline import FakeLLM, FakeSTT, cfg, wav  # noqa: F401  (fixtures)


def _xml(docx_path):
    with zipfile.ZipFile(docx_path) as z:
        return z.read("word/document.xml").decode("utf-8")


def test_rtl_detection():
    assert is_rtl("امروز روز خوبی بود")
    assert not is_rtl("Added CAN heartbeat")
    assert is_rtl("تغذیه را به USB-C تغییر دادم")


def test_markdown_to_docx(tmp_path):
    md = "---\nid: x\n---\n# Title\n\n## Added\n- **CAN** heartbeat `500 ms`\n\n<div dir=\"rtl\">\n\nامروز کنار ساحل قدم زدم.\n\n</div>\n"
    out = markdown_to_docx(md, tmp_path / "a.docx")
    xml = _xml(out)
    assert "Title" in xml and "heartbeat" in xml and "امروز کنار ساحل" in xml
    assert "<w:bidi" in xml and "id: x" not in xml


def test_word_flag_on_note_and_release(cfg, wav):  # noqa: F811
    a = Agent(cfg, stt=FakeSTT("x"), llm=FakeLLM({"kind": "project", "project": "PA", "version": "1.0",
                                                 "items": [{"type": "added", "text": "USB-C power"}]}))
    e = a.process_text("added usb-c", mode="project")
    assert "word_files" not in e                      # unchecked → no Word file
    e = a.process_text("added usb-c again", mode="project", word=True)
    assert e["word_files"] and Path(e["word_files"][0]).suffix == ".docx" and Path(e["word_files"][0]).exists()


def test_server_word_downloads_and_stats(cfg, wav):  # noqa: F811
    a = Agent(cfg, stt=FakeSTT("a diary note"), llm=FakeLLM())
    c = TestClient(create_app(a))
    job = c.post("/api/record", files={"file": ("r.webm", wav.read_bytes(), "audio/webm")},
                 data={"mode": "diary", "word": "true"}).json()
    for _ in range(60):
        j = c.get(f"/api/jobs/{job['id']}").json()
        if j["status"] in ("done", "error"):
            break
        time.sleep(0.05)
    assert j["status"] == "done", j
    dl = j["result"]["downloads"]
    assert dl and dl[0]["name"].endswith(".docx")
    r = c.get(dl[0]["url"])
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert c.get("/api/file?path=../../etc/passwd").status_code == 404
    st = c.get("/api/stats?days=30").json()
    assert len(st["days"]) == 30 and st["totals"]["diary"] == 1
    assert c.get("/static/vendor/d3.min.js").status_code == 200
