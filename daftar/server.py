"""FastAPI server: browser recorder UI + JSON API. GPU work runs on one background worker, in order."""
from __future__ import annotations

import logging
import secrets
import tempfile
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .agent import Agent

log = logging.getLogger("daftar.server")
WEB = Path(__file__).parent / "web"


class TextIn(BaseModel):
    text: str
    mode: str = "auto"
    project: str | None = None
    version: str | None = None
    word: bool = False


class ReleaseIn(BaseModel):
    project: str
    version: str | None = None
    language: str | None = None
    word: bool = False


class SummaryIn(BaseModel):
    start: str | None = None
    end: str | None = None
    language: str | None = None
    word: bool = False


def _public(entry: dict, root: Path | None = None) -> dict:
    out = {k: v for k, v in entry.items() if k != "segments"}
    if root is not None:
        out["downloads"] = _links(root, out.get("word_files", []))
    return out


def _links(root: Path, paths) -> list[dict]:
    """Download links for files inside the data folder."""
    links = []
    for p in paths or []:
        try:
            rel = Path(p).resolve().relative_to(root.resolve())
        except ValueError:
            continue
        links.append({"name": Path(p).name, "url": f"/api/file?path={rel.as_posix()}"})
    return links


def create_app(agent: Agent) -> FastAPI:
    app = FastAPI(title="Daftar")
    app.mount("/static", StaticFiles(directory=WEB), name="static")
    root = agent.store.root
    pool = ThreadPoolExecutor(max_workers=1)
    jobs: dict[str, dict] = {}
    lock = threading.Lock()

    def _output(path: Path, word: bool) -> dict:
        res = {"path": str(path), "markdown": path.read_text(encoding="utf-8"), "downloads": _links(root, [path])}
        if word:
            docs, err = agent.word_copies([path])
            res["downloads"] = _links(root, docs) + res["downloads"]
            if err:
                res["word_error"] = err
        return res

    def submit(kind: str, fn, *args, **kw) -> dict:
        jid = secrets.token_hex(6)
        with lock:
            jobs[jid] = {"id": jid, "kind": kind, "status": "queued"}

        def run():
            jobs[jid]["status"] = "running"
            try:
                jobs[jid]["result"] = fn(*args, **kw)
                jobs[jid]["status"] = "done"
            except Exception as e:  # noqa: BLE001
                log.error("job %s failed: %s", jid, traceback.format_exc())
                jobs[jid].update(status="error", error=str(e))

        pool.submit(run)
        return jobs[jid]

    @app.get("/")
    def index():
        return FileResponse(WEB / "index.html")

    @app.get("/api/health")
    def health():
        return {"ok": True, "data_dir": str(agent.store.root), "llm": agent.cfg.llm.model, "stt": agent.cfg.stt.model}

    @app.post("/api/record")
    async def record(file: UploadFile = File(...), mode: str = Form("auto"), project: str = Form(""),
                     version: str = Form(""), language: str = Form(""), word: bool = Form(False)):
        suffix = Path(file.filename or "rec.webm").suffix or ".webm"
        tmp = Path(tempfile.mkstemp(suffix=suffix, prefix="daftar-")[1])
        tmp.write_bytes(await file.read())

        def work():
            try:
                return _public(agent.process_audio(tmp, mode=mode, project=project or None, version=version or None,
                                                   language=language or None, word=word), root)
            finally:
                tmp.unlink(missing_ok=True)

        return submit("record", work)

    @app.post("/api/text")
    def text(body: TextIn):
        if not body.text.strip():
            raise HTTPException(400, "empty text")
        return submit("text", lambda: _public(agent.process_text(body.text, body.mode, body.project, body.version,
                                                                 word=body.word), root))

    @app.post("/api/release")
    def release(body: ReleaseIn):
        def work():
            path, md = agent.build_release(body.project, body.version, body.language)
            return _output(path, body.word)
        return submit("release", work)

    @app.post("/api/summary")
    def summary(body: SummaryIn):
        def work():
            path, md = agent.summarize(body.start, body.end, body.language)
            return _output(path, body.word)
        return submit("summary", work)

    @app.post("/api/entries/{entry_id}/reprocess")
    def reprocess(entry_id: str, word: bool = False):
        return submit("reprocess", lambda: _public(agent.reprocess(entry_id, word=word), root))

    @app.get("/api/stats")
    def stats(days: int = 30):
        return agent.stats(days)

    @app.get("/api/file")
    def file(path: str):
        target = (root / path).resolve()
        if not target.is_relative_to(root.resolve()) or not target.is_file():
            raise HTTPException(404, "file not found")
        return FileResponse(target, filename=target.name)

    @app.get("/api/jobs/{jid}")
    def job(jid: str):
        if jid not in jobs:
            raise HTTPException(404, "unknown job")
        return jobs[jid]

    @app.get("/api/entries")
    def entries(limit: int = 30):
        return [_public(e, root) for e in agent.store.recent(limit)]

    @app.get("/api/projects")
    def projects():
        out = []
        for name in agent.store.project_names([p.name for p in agent.cfg.projects]):
            notes = agent.store.project_notes(name)
            out.append({
                "name": name,
                "notes": len(notes),
                "unreleased": sum(1 for n in notes if not n.get("released_in")),
                "versions": sorted({n["version"] for n in notes if n.get("version")}),
                "releases": [r["version"] for r in agent.store.releases(name)] if notes else [],
            })
        return out

    @app.get("/api/audio/{entry_id}")
    def audio(entry_id: str):
        e = agent.store.load_entry(entry_id)
        if not e.get("audio"):
            raise HTTPException(404)
        return FileResponse(agent.store.root / e["audio"])

    return app
