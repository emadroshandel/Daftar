"""End-to-end tests with a fake Whisper and a fake LLM (no GPU needed)."""
import json
import time
from pathlib import Path

import pytest

from daftar.agent import Agent
from daftar.config import Config, Project
from daftar.llm import LLMError
from daftar.store import norm_version, version_key


class FakeSTT:
    def __init__(self, text, lang="en"):
        self.text, self.lang = text, lang

    def transcribe(self, path, language=None):
        assert Path(path).exists()
        return {"text": self.text, "language": language or self.lang, "language_probability": 0.97,
                "duration": 12.0, "segments": [{"start": 0, "end": 12, "text": self.text}], "engine": "fake"}


class FakeLLM:
    def __init__(self, analysis=None, fail=False):
        self.analysis = analysis or {}
        self.fail = fail
        self.calls = []

    def chat(self, system, user, schema=None, temperature=None):
        if self.fail:
            raise LLMError("offline")
        self.calls.append(system[:40])
        if system.startswith("You clean up"):
            return user.replace(" um ", " ").strip()
        if system.startswith("You write release notes"):
            ctx = json.loads(user)
            lines = ["## Summary", f"Release {ctx['version']} of {ctx['project']}.", "## Added"]
            items = lambda t: list(dict.fromkeys(i["text"] for n in ctx["notes"] for i in n["items"] if i["type"] == t))
            lines += [f"- {x}" for x in items("added")]
            lines += ["## Fixed"] + [f"- {x}" for x in items("fixed")]
            return "\n".join(lines)
        if system.startswith("You summarise"):
            return "## Overview\nA calm week."
        return "translated"

    def chat_json(self, system, user, schema):
        if self.fail:
            raise LLMError("offline")
        base = {"kind": "diary", "language": "en", "title": "A day", "summary": "s", "tags": ["life"],
                "project": None, "version": None, "component": None, "items": [], "command": None}
        base.update(self.analysis)
        return base


@pytest.fixture
def cfg(tmp_path):
    c = Config(data_dir=tmp_path / "data")
    c.projects = [Project("Project Alpha", ["PA", "پروژه آلفا"])]
    return c


@pytest.fixture
def wav(tmp_path):
    p = tmp_path / "memo.webm"
    p.write_bytes(b"\x1aE\xdf\xa3fake")
    return p


def test_diary_voice_entry(cfg, wav):
    a = Agent(cfg, stt=FakeSTT("Today um I walked to the beach.", "en"), llm=FakeLLM())
    e = a.process_audio(wav)
    assert e["kind"] == "diary" and e["status"] == "documented"
    day = Path(e["files"][0])
    txt = day.read_text()
    assert "I walked to the beach" in txt and "#life" in txt
    assert (a.store.root / e["audio"]).exists()


def test_farsi_diary_is_rtl(cfg, wav):
    llm = FakeLLM({"language": "fa", "title": "روز خوب"})
    a = Agent(cfg, stt=FakeSTT("امروز روز خوبی بود", "fa"), llm=llm)
    e = a.process_audio(wav)
    txt = Path(e["files"][0]).read_text(encoding="utf-8")
    assert 'dir="rtl"' in txt and "امروز روز خوبی بود" in txt


def test_project_alias_and_release(cfg, wav):
    a1 = {"kind": "project", "project": "PA", "version": "۲.۱", "component": "firmware",
          "items": [{"type": "added", "text": "CAN heartbeat every 500 ms"}, {"type": "fixed", "text": "e-paper ghosting"}]}
    a = Agent(cfg, stt=FakeSTT("PA firmware update"), llm=FakeLLM(a1))
    e = a.process_audio(wav)
    assert e["project"] == "Project Alpha" and e["version"] == "2.1"
    # an untagged later note is also included in the release
    a.llm = FakeLLM({"kind": "project", "project": "project alpha", "items": [{"type": "added", "text": "Palm interface menu"}]})
    e2 = a.process_text("added palm interface menu", mode="project")
    assert e2["project"] == "Project Alpha" and e2["version"] is None
    a.llm = FakeLLM()
    path, md = a.build_release("pa", "v2.1")
    assert "CAN heartbeat" in md and "Palm interface" in md and "e-paper ghosting" in md
    changelog = (path.parent.parent / "CHANGELOG.md").read_text()
    assert "## 2.1" in changelog
    assert all(n["released_in"] == "2.1" for n in a.store.project_notes("Project Alpha"))
    # nothing left unreleased
    with pytest.raises(ValueError):
        a.select_release_notes("Project Alpha", None)


def test_voice_command_builds_release(cfg, wav):
    a = Agent(cfg, stt=FakeSTT("x"), llm=FakeLLM({"kind": "project", "project": "PA",
                                                 "items": [{"type": "added", "text": "USB-C power"}]}))
    a.process_text("added usb-c power", mode="project")
    a.llm = FakeLLM({"kind": "command", "command": {"action": "release_notes", "project": "PA", "version": "3.0"}})
    e = a.process_text("prepare the release notes for PA version 3.0")
    assert e["status"] == "command_done", e.get("result")
    assert Path(e["result"]["path"]).name == "3.0.md"


def test_ui_mode_overrides_model(cfg):
    a = Agent(cfg, llm=FakeLLM({"kind": "project", "project": "PA"}))
    e = a.process_text("thinking about PA while walking", mode="diary")
    assert e["kind"] == "diary" and e["project"] is None


def test_llm_offline_keeps_transcript_and_reprocess(cfg, wav):
    a = Agent(cfg, stt=FakeSTT("Raw words that must not be lost"), llm=FakeLLM(fail=True))
    e = a.process_audio(wav)
    assert e["status"] == "transcribed_only"
    assert "must not be lost" in Path(e["files"][0]).read_text()
    a.llm = FakeLLM()
    e2 = a.reprocess(e["id"])
    assert e2["status"] == "documented"


def test_summary(cfg):
    a = Agent(cfg, llm=FakeLLM())
    a.process_text("A walk on the beach", mode="diary")
    path, md = a.summarize()
    assert "calm week" in md and path.exists()


def test_versions():
    assert norm_version("نسخه ۲.۱") == "2.1"
    assert version_key("v2.1.0") == version_key("2.1")
    assert version_key("Rev B") == "rev b"


def test_server_endpoints(cfg, wav):
    from fastapi.testclient import TestClient
    from daftar.server import create_app

    a = Agent(cfg, stt=FakeSTT("server diary note"), llm=FakeLLM())
    c = TestClient(create_app(a))
    assert c.get("/").status_code == 200
    job = c.post("/api/record", files={"file": ("r.webm", wav.read_bytes(), "audio/webm")},
                 data={"mode": "auto", "project": "", "version": "", "language": ""}).json()
    for _ in range(50):
        j = c.get(f"/api/jobs/{job['id']}").json()
        if j["status"] in ("done", "error"):
            break
        time.sleep(0.05)
    assert j["status"] == "done", j
    assert j["result"]["raw_text"] == "server diary note"
    assert c.get("/api/entries").json()[0]["id"] == j["result"]["id"]
    assert c.get(f"/api/audio/{j['result']['id']}").status_code == 200
    assert isinstance(c.get("/api/projects").json(), list)


class BrokenSTT:
    def transcribe(self, path, language=None):
        raise RuntimeError("Unable to load any of {libcudnn_ops.so.9}")


def test_stt_failure_is_recorded_and_retryable(cfg, wav):
    a = Agent(cfg, stt=BrokenSTT(), llm=FakeLLM())
    with pytest.raises(RuntimeError):
        a.process_audio(wav)
    e = a.store.recent(1)[0]
    assert e["status"] == "stt_failed" and "libcudnn" in e["error"]
    a._stt = FakeSTT("now it works")
    e2 = a.reprocess(e["id"])
    assert e2["status"] == "documented" and e2["raw_text"] == "now it works"
