"""The Daftar agent: audio -> transcript -> cleaned & filed note -> diary / project log / release notes."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

from . import prompts as P
from .config import Config
from .llm import LLMClient, LLMError
from .export import ExportUnavailable, export_markdown_file
from .store import Store, norm_version, slugify, version_key

log = logging.getLogger("daftar.agent")

MODES = ("auto", "diary", "project")


class Agent:
    def __init__(self, cfg: Config, stt=None, llm=None, store: Store | None = None):
        self.cfg = cfg
        self._stt = stt
        self.llm = llm or LLMClient(cfg.llm)
        self.store = store or Store(cfg.data_dir)

    @property
    def stt(self):
        if self._stt is None:
            from .stt import make_transcriber

            self._stt = make_transcriber(self.cfg.stt)
        return self._stt

    # ------------------------------------------------------------------ helpers
    def canonical_project(self, name: str | None) -> str | None:
        if not name or not str(name).strip():
            return None
        name = str(name).strip()
        key = name.lower()
        for p in self.cfg.projects:
            if key == p.name.lower() or key in (a.lower() for a in p.aliases):
                return p.name
        for existing in self.store.project_names([]):
            if slugify(existing) == slugify(name):
                return existing
        return name

    def _projects_prompt(self) -> str:
        names = self.store.project_names([p.name for p in self.cfg.projects])
        aliases = {p.name: p.aliases for p in self.cfg.projects}
        if not names:
            return "(none yet)"
        return "; ".join(f"{n}: {', '.join(aliases.get(n, [])) or '-'}" for n in names)

    def word_copies(self, paths) -> tuple[list[str], str | None]:
        """Write a .docx next to each Markdown file. Returns (docx paths, error message or None)."""
        out, err = [], None
        for p in paths:
            p = Path(p)
            if p.suffix != ".md" or not p.exists():
                continue
            try:
                out.append(str(export_markdown_file(p)))
            except ExportUnavailable as e:
                return out, str(e)
            except Exception as e:  # noqa: BLE001
                err = f"Word export failed for {p.name}: {e}"
        return out, err

    # ------------------------------------------------------------------ intake
    def process_audio(self, path: str | Path, mode: str = "auto", project: str | None = None,
                      version: str | None = None, language: str | None = None, word: bool = False) -> dict:
        now = self.cfg.now()
        entry_id = self.store.new_id(now)
        audio = self.store.store_audio(Path(path), entry_id, now)
        entry = self._new_entry(entry_id, now, "voice", mode, project, version)
        entry["audio"] = str(audio.relative_to(self.store.root))
        entry["status"] = "transcribing"
        self.store.save_entry(entry)          # audio is safe on disk before anything can fail
        try:
            stt = self.stt.transcribe(audio, language=language or None)
        except Exception as e:
            entry.update(status="stt_failed", title="Recording (not transcribed yet)", error=f"Speech-to-text failed: {e}")
            self.store.save_entry(entry)
            raise
        entry["stt"] = {k: stt[k] for k in ("language", "language_probability", "duration", "engine")}
        entry["segments"] = stt["segments"]
        entry["raw_text"] = stt["text"]
        return self._finish(self._document(entry), word)

    def process_text(self, text: str, mode: str = "auto", project: str | None = None,
                     version: str | None = None, word: bool = False) -> dict:
        now = self.cfg.now()
        entry = self._new_entry(self.store.new_id(now), now, "typed", mode, project, version)
        entry["raw_text"] = text.strip()
        return self._finish(self._document(entry), word)

    def _finish(self, entry: dict, word: bool) -> dict:
        """Optional Word copies of everything this note produced (diary day / project note / command output)."""
        if not word:
            return entry
        paths = list(entry.get("files", []))
        if entry.get("result", {}).get("path"):
            paths.append(entry["result"]["path"])
        docs, err = self.word_copies(paths)
        entry["word_files"] = docs
        if err:
            entry["word_error"] = err
        return entry

    def reprocess(self, entry_id: str, word: bool = False) -> dict:
        entry = self.store.load_entry(entry_id)
        if entry.get("audio") and not entry.get("raw_text"):
            stt = self.stt.transcribe(self.store.root / entry["audio"], language=None)
            entry["stt"] = {k: stt[k] for k in ("language", "language_probability", "duration", "engine")}
            entry["raw_text"] = stt["text"]
            entry["segments"] = stt["segments"]
        old_kind, old_day = entry.get("kind"), entry["created"][:10]
        entry = self._document(entry)
        if old_kind == "diary" and entry.get("kind") != "diary":
            self.store.render_diary_day(old_day)
        return self._finish(entry, word)

    def _new_entry(self, entry_id, now: datetime, source, mode, project, version) -> dict:
        mode = mode if mode in MODES else "auto"
        return {
            "id": entry_id,
            "created": now.isoformat(timespec="seconds"),
            "source": source,
            "mode": mode,
            "hints": {"project": project or None, "version": norm_version(version)},
            "kind": None,
            "status": "new",
        }

    # ------------------------------------------------------------------ documentation
    def _document(self, entry: dict) -> dict:
        raw = (entry.get("raw_text") or "").strip()
        if not raw:
            entry.update(status="empty", kind="diary" if entry["mode"] != "project" else "project",
                         title="(no speech detected)")
            self.store.save_entry(entry)
            return entry

        hints = entry.get("hints", {})
        try:
            vocab = ", ".join(self.cfg.stt.vocabulary) or "-"
            entry["clean_text"] = self.llm.chat(P.CLEAN_SYSTEM.format(vocabulary=vocab), raw) or raw
            sysmsg = P.ANALYZE_SYSTEM.format(
                projects=self._projects_prompt(),
                today=self.cfg.now().date().isoformat(),
                mode_hint=entry["mode"],
                project_hint=hints.get("project") or "none",
                version_hint=hints.get("version") or "none",
            )
            a = self.llm.chat_json(sysmsg, entry["clean_text"], P.ANALYZE_SCHEMA)
        except LLMError as e:
            log.warning("LLM step failed, keeping raw transcript: %s", e)
            entry.update(status="transcribed_only", error=str(e), clean_text=raw,
                         kind="project" if entry["mode"] == "project" and hints.get("project") else "diary",
                         title="Unprocessed note", tags=[], items=[],
                         project=self.canonical_project(hints.get("project")), version=hints.get("version"))
            if entry["kind"] == "project" and not entry["project"]:
                entry["kind"] = "diary"
            self.store.save_entry(entry)
            entry["files"] = [str(p) for p in self.store.render(entry)]
            return entry

        kind = a.get("kind") or "diary"
        if entry["mode"] in ("diary", "project"):      # explicit UI choice wins over the model
            kind = entry["mode"]
        project = self.canonical_project(hints.get("project") or a.get("project"))
        if kind == "project" and not project:
            project = "Unsorted"
        entry.update(
            kind=kind,
            language=a.get("language") or entry.get("stt", {}).get("language"),
            title=(a.get("title") or "").strip()[:120],
            summary=a.get("summary") or "",
            tags=[t.strip().lower() for t in a.get("tags", []) if t and t.strip()][:8],
            project=project if kind != "diary" else None,
            version=hints.get("version") or norm_version(a.get("version")),
            component=a.get("component"),
            items=[i for i in a.get("items", []) if i.get("text")] if kind == "project" else [],
            status="documented",
        )
        entry.pop("error", None)

        if kind == "diary" and self.cfg.output.diary_translation and entry["language"] not in (
            self.cfg.output.diary_translation, None
        ):
            lang = self.cfg.output.diary_translation
            try:
                entry["translation"] = self.llm.chat(
                    P.TRANSLATE_SYSTEM.format(language_name=P.LANG_NAMES.get(lang, lang)), entry["clean_text"])
            except LLMError as e:
                log.warning("translation failed: %s", e)

        self.store.save_entry(entry)
        entry["files"] = [str(p) for p in self.store.render(entry)]

        if kind == "command":
            entry["command"] = a.get("command") or {}
            entry["result"] = self._run_command(entry["command"])
            entry["status"] = "command_done" if entry["result"].get("ok") else "command_failed"
            self.store.save_entry(entry)
        return entry

    def _run_command(self, cmd: dict) -> dict:
        action = (cmd or {}).get("action")
        try:
            if action == "release_notes":
                project = self.canonical_project(cmd.get("project"))
                if not project:
                    return {"ok": False, "message": "Which project? I could not hear a project name."}
                path, _ = self.build_release(project, cmd.get("version"), language=cmd.get("language"))
                return {"ok": True, "message": f"Release notes written: {path}", "path": str(path)}
            if action == "summary":
                path, _ = self.summarize(cmd.get("start"), cmd.get("end"), language=cmd.get("language"))
                return {"ok": True, "message": f"Summary written: {path}", "path": str(path)}
            return {"ok": False, "message": f"Unknown command: {action}"}
        except (ValueError, LLMError) as e:
            return {"ok": False, "message": str(e)}

    # ------------------------------------------------------------------ release notes
    def select_release_notes(self, project: str, version: str | None) -> tuple[list[dict], str]:
        notes = self.store.project_notes(project)
        if not notes:
            raise ValueError(f"No project notes found for '{project}'.")
        version = norm_version(version)
        if version:
            tagged = [n for n in notes if version_key(n.get("version")) == version_key(version)]
            untagged_open = [n for n in notes if not n.get("version") and not n.get("released_in")]
            chosen = sorted(tagged + untagged_open, key=lambda n: n["created"])
            how = f"{len(tagged)} note(s) tagged {version} + {len(untagged_open)} untagged unreleased note(s)"
        else:
            chosen = [n for n in notes if not n.get("released_in")]
            how = f"{len(chosen)} unreleased note(s)"
        if not chosen:
            raise ValueError(f"No notes to compile for {project} {version or ''}".strip())
        return chosen, how

    def build_release(self, project: str, version: str | None, language: str | None = None) -> tuple[Path, str]:
        project = self.canonical_project(project) or project
        notes, _ = self.select_release_notes(project, version)
        version = norm_version(version)
        tagged = [n["version"] for n in notes if n.get("version") and version and version_key(n["version"]) == version_key(version)]
        if tagged:  # reuse the spelling already used in the notes ("2.1" rather than "v2.1")
            version = max(set(tagged), key=tagged.count)
        version = version or f"unreleased-{self.cfg.now():%Y%m%d}"
        lang = language or self.cfg.output.release_language
        prev = [r for r in self.store.releases(project) if version_key(r["version"]) != version_key(version)]
        context = {
            "project": project,
            "version": version,
            "previous_release": prev[-1]["version"] if prev else None,
            "notes": [
                {"date": n["created"][:16], "version": n.get("version"), "component": n.get("component"),
                 "items": n.get("items", []), "text": n.get("clean_text", "")}
                for n in notes
            ],
        }
        body = self.llm.chat(
            P.RELEASE_SYSTEM.format(language_name=P.LANG_NAMES.get(lang, lang)),
            json.dumps(context, ensure_ascii=False, indent=1),
        )
        released = self.cfg.now().isoformat(timespec="seconds")
        ids = [n["id"] for n in notes]
        path = self.store.write_release(project, version, released, body, ids)
        for n in notes:
            n["released_in"] = version
            if not n.get("version"):
                n["version"] = version
            self.store.save_entry(n)
            self.store.render_project_note(n)
        return path, body

    # ------------------------------------------------------------------ diary summary
    def summarize(self, start: str | None = None, end: str | None = None, language: str | None = None) -> tuple[Path, str]:
        today = self.cfg.now().date()
        end_d = date.fromisoformat(end) if end else today
        start_d = date.fromisoformat(start) if start else end_d - timedelta(days=6)
        entries = [
            e for e in self.store.iter_entries()
            if e.get("kind") == "diary" and start_d.isoformat() <= e["created"][:10] <= end_d.isoformat()
            and e.get("status") != "empty"
        ]
        if not entries:
            raise ValueError(f"No diary entries between {start_d} and {end_d}.")
        lang = language or self.cfg.output.summary_language
        if lang == "same":
            fa = sum(1 for e in entries if e.get("language") == "fa")
            lang = "fa" if fa > len(entries) / 2 else "en"
        text = "\n\n".join(f"### {e['created'][:16]} — {e.get('title', '')}\n{e.get('clean_text', '')}" for e in entries)
        body = self.llm.chat(P.SUMMARY_SYSTEM.format(language_name=P.LANG_NAMES.get(lang, lang)), text)
        path = self.store.write_summary(start_d.isoformat(), end_d.isoformat(), body, len(entries))
        return path, body

    # ------------------------------------------------------------------ insights
    def stats(self, days: int = 30) -> dict:
        """Data for the Insights charts: notes per day and change types per project."""
        days = max(7, min(int(days), 366))
        today = self.cfg.now().date()
        start = today - timedelta(days=days - 1)
        per_day = {(start + timedelta(days=i)).isoformat(): {"diary": 0, "project": 0} for i in range(days)}
        projects: dict[str, dict] = {}
        totals = {"diary": 0, "project": 0, "minutes": 0.0}
        for e in self.store.iter_entries():
            kind = e.get("kind")
            day = e["created"][:10]
            if kind in ("diary", "project") and day in per_day and e.get("status") != "empty":
                per_day[day][kind] += 1
                totals[kind] += 1
                totals["minutes"] += float((e.get("stt") or {}).get("duration") or 0) / 60
            if kind == "project" and e.get("project"):
                p = projects.setdefault(e["project"], {"name": e["project"], "types": {}, "notes": 0, "unreleased": 0})
                p["notes"] += 1
                p["unreleased"] += 0 if e.get("released_in") else 1
                for it in e.get("items", []):
                    t = it.get("type") or "note"
                    p["types"][t] = p["types"].get(t, 0) + 1
        return {
            "days": [{"date": d, **v} for d, v in per_day.items()],
            "projects": sorted(projects.values(), key=lambda p: -p["notes"]),
            "totals": {**totals, "minutes": round(totals["minutes"], 1)},
        }
