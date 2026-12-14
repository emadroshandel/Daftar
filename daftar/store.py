"""File-based storage. JSON entries are the source of truth; Markdown files are regenerated views.

<data_dir>/
  audio/YYYY/MM/<id>.<ext>
  entries/YYYY/MM/<id>.json
  diary/YYYY/MM/YYYY-MM-DD.md
  diary/summaries/<start>_<end>.md
  projects/<slug>/notes/<id>.md
  projects/<slug>/releases/<version>.md
  projects/<slug>/CHANGELOG.md
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
from datetime import datetime
from pathlib import Path

ITEM_LABELS = {
    "added": "Added", "changed": "Changed", "fixed": "Fixed", "removed": "Removed",
    "issue": "Issue", "test": "Test", "todo": "To do", "decision": "Decision", "note": "Note",
}
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def slugify(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", name.strip().lower(), flags=re.UNICODE)
    return re.sub(r"-{2,}", "-", s).strip("-") or "untitled"


def version_filename(v: str) -> str:
    return re.sub(r"[^\w.\-]+", "-", v.strip(), flags=re.UNICODE).strip("-.") or "unversioned"


def norm_version(v: str | None) -> str | None:
    if not v:
        return None
    v = str(v).translate(_DIGITS).strip()
    v = re.sub(r"^(version|ver\.?|نسخه)\s*", "", v, flags=re.I).strip()
    return v or None


def version_key(v: str | None) -> str:
    """Comparable key: 'v2.1' == '2.1' == '2.1.0'."""
    v = (norm_version(v) or "").lower().lstrip("v").strip()
    parts = v.split(".")
    while len(parts) > 1 and parts[-1] == "0":
        parts.pop()
    return ".".join(parts)


def _dir_dir(name: str | None) -> str:
    return "rtl" if name == "fa" else "auto"


class Store:
    def __init__(self, root: Path):
        self.root = Path(root).expanduser()
        for d in ("audio", "entries", "diary", "projects"):
            (self.root / d).mkdir(parents=True, exist_ok=True)

    # ---------- ids & audio ----------
    @staticmethod
    def new_id(now: datetime) -> str:
        return f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"

    def store_audio(self, src: Path, entry_id: str, now: datetime) -> Path:
        dest_dir = self.root / "audio" / f"{now:%Y}" / f"{now:%m}"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{entry_id}{Path(src).suffix.lower() or '.wav'}"
        if Path(src).resolve() != dest.resolve():
            shutil.copy2(src, dest)
        return dest

    # ---------- entries ----------
    def _entry_path(self, entry_id: str) -> Path:
        return self.root / "entries" / entry_id[:4] / entry_id[4:6] / f"{entry_id}.json"

    def save_entry(self, entry: dict) -> Path:
        p = self._entry_path(entry["id"])
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
        return p

    def load_entry(self, entry_id: str) -> dict:
        return json.loads(self._entry_path(entry_id).read_text(encoding="utf-8"))

    def iter_entries(self):
        for p in sorted((self.root / "entries").glob("*/*/*.json")):
            try:
                yield json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue

    def recent(self, limit: int = 20) -> list[dict]:
        return sorted(self.iter_entries(), key=lambda e: e["created"], reverse=True)[:limit]

    def project_names(self, configured: list[str]) -> list[str]:
        names = {n for n in configured}
        names |= {e["project"] for e in self.iter_entries() if e.get("project")}
        return sorted(names, key=str.lower)

    # ---------- markdown rendering ----------
    def render(self, entry: dict) -> list[Path]:
        out = []
        if entry.get("kind") == "diary":
            out.append(self.render_diary_day(entry["created"][:10]))
        elif entry.get("kind") == "project":
            out.append(self.render_project_note(entry))
        return out

    def render_diary_day(self, day: str) -> Path:
        entries = sorted(
            (e for e in self.iter_entries() if e.get("kind") == "diary" and e["created"][:10] == day),
            key=lambda e: e["created"],
        )
        y, m = day[:4], day[5:7]
        path = self.root / "diary" / y / m / f"{day}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"# {day}", ""]
        for e in entries:
            hhmm = e["created"][11:16]
            lines += [f"## {hhmm} — {e.get('title') or 'Entry'}", ""]
            if e.get("tags"):
                lines += [" ".join(f"#{t}" for t in e["tags"]), ""]
            body = e.get("clean_text") or e.get("raw_text") or ""
            lines += [f'<div dir="{_dir_dir(e.get("language"))}">', "", body, "", "</div>", ""]
            if e.get("translation"):
                lines += ["<details><summary>Translation</summary>", "", e["translation"], "", "</details>", ""]
            if e.get("audio"):
                lines += [f"<sub>audio: `{e['audio']}` · {e.get('stt', {}).get('duration', '?')} s · id `{e['id']}`</sub>", ""]
        if not entries:
            path.unlink(missing_ok=True)
            return path
        path.write_text("\n".join(lines), encoding="utf-8")
        return path

    def project_dir(self, project: str) -> Path:
        d = self.root / "projects" / slugify(project)
        (d / "notes").mkdir(parents=True, exist_ok=True)
        (d / "releases").mkdir(parents=True, exist_ok=True)
        return d

    def render_project_note(self, e: dict) -> Path:
        d = self.project_dir(e["project"])
        path = d / "notes" / f"{e['id']}.md"
        fm = [
            "---",
            f"id: {e['id']}",
            f"date: {e['created']}",
            f"project: {e['project']}",
            f"version: {e.get('version') or ''}",
            f"component: {e.get('component') or ''}",
            f"released_in: {e.get('released_in') or ''}",
            f"tags: [{', '.join(e.get('tags', []))}]",
            "---",
            "",
            f"# {e.get('title') or 'Update'}",
            "",
        ]
        if e.get("items"):
            for it in e["items"]:
                fm.append(f"- **{ITEM_LABELS.get(it.get('type'), it.get('type', 'Note').title())}:** {it.get('text', '')}")
            fm.append("")
        fm += ["## Transcript", "", f'<div dir="{_dir_dir(e.get("language"))}">', "", e.get("clean_text") or e.get("raw_text") or "", "", "</div>", ""]
        path.write_text("\n".join(fm), encoding="utf-8")
        return path

    def project_notes(self, project: str) -> list[dict]:
        key = slugify(project)
        return sorted(
            (e for e in self.iter_entries() if e.get("kind") == "project" and e.get("project") and slugify(e["project"]) == key),
            key=lambda e: e["created"],
        )

    # ---------- releases ----------
    def releases(self, project: str) -> list[dict]:
        out = []
        for p in (self.project_dir(project) / "releases").glob("*.md"):
            text = p.read_text(encoding="utf-8")
            m = re.search(r"^released: (.+)$", text, re.M)
            v = re.search(r"^version: (.+)$", text, re.M)
            out.append({"path": p, "version": v.group(1).strip() if v else p.stem, "released": m.group(1).strip() if m else ""})
        return sorted(out, key=lambda r: r["released"])

    def write_release(self, project: str, version: str, released: str, body_md: str, note_ids: list[str]) -> Path:
        d = self.project_dir(project)
        path = d / "releases" / f"{version_filename(version)}.md"
        header = [
            "---",
            f"project: {project}",
            f"version: {version}",
            f"released: {released}",
            f"notes: [{', '.join(note_ids)}]",
            "---",
            "",
            f"# {project} — {version}",
            "",
            f"_Released {released[:10]} · compiled from {len(note_ids)} voice note(s)_",
            "",
        ]
        path.write_text("\n".join(header) + body_md.strip() + "\n", encoding="utf-8")
        self.rebuild_changelog(project)
        return path

    def rebuild_changelog(self, project: str) -> Path:
        d = self.project_dir(project)
        parts = [f"# Changelog — {project}", "", "_Generated by Daftar from voice notes. Newest first._", ""]
        for r in reversed(self.releases(project)):
            text = r["path"].read_text(encoding="utf-8")
            body = re.sub(r"^---.*?---\s*", "", text, count=1, flags=re.S)
            body = re.sub(r"^# .*\n", "", body, count=1)
            body = re.sub(r"^## ", "### ", body, flags=re.M)
            parts += [f"## {r['version']} — {r['released'][:10]}", "", body.strip(), ""]
        path = d / "CHANGELOG.md"
        path.write_text("\n".join(parts), encoding="utf-8")
        return path

    def write_summary(self, start: str, end: str, body_md: str, n: int) -> Path:
        path = self.root / "diary" / "summaries" / f"{start}_{end}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# Diary summary {start} → {end}\n\n_{n} entries_\n\n{body_md.strip()}\n", encoding="utf-8")
        return path
