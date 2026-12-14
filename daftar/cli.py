"""Command line: daftar serve | add | text | release | summary | projects | reprocess | check"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import load_config


def _agent(args):
    from .agent import Agent

    cfg = load_config(args.config)
    return Agent(cfg)


def _print_entry(e: dict) -> None:
    print(f"[{e['id']}] {e.get('kind')} · {e.get('status')}" + (f" · {e['project']}" if e.get("project") else "")
          + (f" v{e['version']}" if e.get("version") else ""))
    print(f"  {e.get('title', '')}")
    for it in e.get("items", []):
        print(f"   - {it.get('type')}: {it.get('text')}")
    if e.get("result"):
        print(f"  -> {e['result'].get('message')}")
    for f in e.get("files", []) + e.get("word_files", []):
        print(f"  saved: {f}")
    if e.get("word_error"):
        print(f"  Word: {e['word_error']}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="daftar", description="Local bilingual voice diary & project changelog agent")
    ap.add_argument("--config", help="path to config.toml")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="start the web recorder (default http://127.0.0.1:8765)")
    s.add_argument("--host"); s.add_argument("--port", type=int)
    s.add_argument("--warmup", action="store_true", help="load Whisper into VRAM at startup")

    for name, hlp in (("add", "transcribe & file audio files (voice memos)"), ("text", "file a typed note")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("inputs", nargs="+")
        p.add_argument("--mode", choices=["auto", "diary", "project"], default="auto")
        p.add_argument("--project"); p.add_argument("--version")
        p.add_argument("--word", action="store_true", help="also save a Word (.docx) copy")
        if name == "add":
            p.add_argument("--lang", choices=["en", "fa"], help="force language (default: auto)")

    r = sub.add_parser("release", help="compile release notes for a project version")
    r.add_argument("project"); r.add_argument("version", nargs="?")
    r.add_argument("--lang", choices=["en", "fa"])
    r.add_argument("--dry-run", action="store_true", help="only list the notes that would be used")
    r.add_argument("--word", action="store_true", help="also save a Word (.docx) copy")

    m = sub.add_parser("summary", help="summarise diary entries (default: last 7 days)")
    m.add_argument("--from", dest="start"); m.add_argument("--to", dest="end")
    m.add_argument("--lang", choices=["en", "fa"])
    m.add_argument("--word", action="store_true", help="also save a Word (.docx) copy")

    sub.add_parser("projects", help="list projects and note counts")
    rp = sub.add_parser("reprocess", help="re-run documentation for entries (e.g. after the LLM was offline)")
    rp.add_argument("ids", nargs="*"); rp.add_argument("--pending", action="store_true", help="all transcribed_only entries")
    sub.add_parser("check", help="check GPU, Whisper and LLM setup")

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.cmd == "serve":
        import uvicorn

        from .server import create_app

        agent = _agent(args)
        if args.warmup:
            agent.stt._load()  # type: ignore[attr-defined]
        host = args.host or agent.cfg.server.host
        port = args.port or agent.cfg.server.port
        print(f"Daftar: data in {agent.store.root}\nOpen http://localhost:{port} in your Windows browser")
        uvicorn.run(create_app(agent), host=host, port=port, log_level="warning")
        return

    agent = _agent(args)
    if args.cmd == "add":
        for f in args.inputs:
            _print_entry(agent.process_audio(Path(f), args.mode, args.project, args.version, args.lang, word=args.word))
    elif args.cmd == "text":
        _print_entry(agent.process_text(" ".join(args.inputs), args.mode, args.project, args.version, word=args.word))
    elif args.cmd == "release":
        if args.dry_run:
            notes, how = agent.select_release_notes(agent.canonical_project(args.project), args.version)
            print(how)
            for n in notes:
                print(f"  {n['created'][:16]}  v{n.get('version') or '-':<8} {n.get('title')}")
            return
        path, md = agent.build_release(args.project, args.version, args.lang)
        print(md); print(f"\nWritten: {path}")
        if args.word:
            docs, err = agent.word_copies([path]); print(err or f"Word: {docs[0]}")
    elif args.cmd == "summary":
        path, md = agent.summarize(args.start, args.end, args.lang)
        print(md); print(f"\nWritten: {path}")
        if args.word:
            docs, err = agent.word_copies([path]); print(err or f"Word: {docs[0]}")
    elif args.cmd == "projects":
        for name in agent.store.project_names([p.name for p in agent.cfg.projects]):
            notes = agent.store.project_notes(name)
            rel = [r["version"] for r in agent.store.releases(name)] if notes else []
            print(f"{name}: {len(notes)} notes, {sum(1 for n in notes if not n.get('released_in'))} unreleased, releases: {rel or '-'}")
    elif args.cmd == "reprocess":
        ids = list(args.ids)
        if args.pending:
            ids += [e["id"] for e in agent.store.iter_entries() if e.get("status") == "transcribed_only"]
        for i in ids:
            _print_entry(agent.reprocess(i))
    elif args.cmd == "check":
        from .stt import gpu_report

        print("Config:", agent.cfg.source or "(defaults)")
        print("Data dir:", agent.store.root)
        print(gpu_report())
        print(agent.llm.health())


if __name__ == "__main__":
    sys.exit(main())
