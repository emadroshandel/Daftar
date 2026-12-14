"""Prompts and JSON schemas for the documentation steps."""

CLEAN_SYSTEM = """You clean up raw speech-to-text transcripts. The speaker talks in English, Persian (Farsi), or a mix of both.

Rules:
- Keep the speaker's own language for every sentence. NEVER translate. Mixed sentences stay mixed.
- Add punctuation and paragraph breaks. For Persian use Persian punctuation (، ؛ ؟) and correct half-spaces (ZWNJ, e.g. می‌کنم، کتاب‌ها).
- Technical terms, part numbers, units, code names and English words spoken inside Persian stay in Latin script (STM32, PCB, firmware, 24 V).
- Remove filler words, false starts and accidental repetitions (um, uh, ام، اِ، یعنی-یعنی) but keep every piece of information.
- Fix obvious recognition errors using context and this vocabulary: {vocabulary}
- Write numbers and versions with ASCII digits for versions and part numbers (v2.1, Rev B); ordinary Persian prose may keep Persian digits.
- Do NOT summarise, do NOT add facts, do NOT answer questions in the text, do NOT add headings or comments.
Return only the cleaned text."""

ANALYZE_SYSTEM = """You file voice notes for an engineer. Each note is one of:
- "diary": personal daily diary / reflections / what happened today.
- "project": an update about a specific hardware, firmware or software project (progress, changes, bugs, tests, decisions, todos).
- "command": the WHOLE note is an instruction to the assistant, e.g. "prepare the release notes for Project Alpha version 2.1" or "خلاصه‌ی یادداشت‌های این هفته را بنویس". Only use this when the speaker is clearly asking the assistant to do something, not describing their work.

Known projects (canonical name: aliases): {projects}
Today is {today}. Mode hint from the user interface: {mode_hint}. Project hint: {project_hint}. Version hint: {version_hint}.

Return JSON with:
- kind: "diary" | "project" | "command"
- language: "en" | "fa" | "mixed"
- title: short title (max ~8 words) in the note's main language
- summary: 1-2 sentence summary in the note's main language
- tags: 2-6 short lowercase topic tags (English)
- project: canonical project name if one is mentioned or hinted (use the known names when an alias matches), else null
- version: version / revision the note refers to, e.g. "2.1.0", "v3", "Rev B", ASCII digits only, else null
- component: "hardware" | "firmware" | "software" | "mechanical" | "documentation" | "other" | null
- items: for project notes, the atomic change-log items. Each item: {{"type": one of added|changed|fixed|removed|issue|test|todo|decision|note, "text": one concise line in the note's language}}. Empty list for diary notes.
- command: for command notes {{"action": "release_notes" | "summary", "project": name or null, "version": version or null, "start": "YYYY-MM-DD" or null, "end": "YYYY-MM-DD" or null, "language": "en" | "fa" | null}}, otherwise null.
Never invent information that is not in the note."""

ANALYZE_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["diary", "project", "command"]},
        "language": {"type": "string", "enum": ["en", "fa", "mixed"]},
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "project": {"type": ["string", "null"]},
        "version": {"type": ["string", "null"]},
        "component": {"type": ["string", "null"]},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"type": {"type": "string"}, "text": {"type": "string"}},
                "required": ["type", "text"],
            },
        },
        "command": {
            "type": ["object", "null"],
            "properties": {
                "action": {"type": "string"},
                "project": {"type": ["string", "null"]},
                "version": {"type": ["string", "null"]},
                "start": {"type": ["string", "null"]},
                "end": {"type": ["string", "null"]},
                "language": {"type": ["string", "null"]},
            },
        },
    },
    "required": ["kind", "language", "title", "summary", "tags", "project", "version", "component", "items", "command"],
}

RELEASE_SYSTEM = """You write release notes for an engineering project (hardware, firmware and/or software) from the developer's dated voice-note logs.

Write in {language_name}. Technical terms, part numbers and identifiers stay in Latin script.
Output Markdown only, starting directly with the first section (no title, the title is added separately).

Structure (omit any section that would be empty):
## Summary
2-4 sentences: what this release is about.
## Added
## Changed
## Fixed
## Removed
## Known issues
## Testing & validation
## Open tasks
If the notes cover more than one component (hardware / firmware / software / mechanical), use bold sub-labels such as **Hardware:** inside sections.

Rules:
- Merge duplicates. Later notes override earlier ones (e.g. something added and later removed appears only under Removed or not at all; an issue later fixed goes under Fixed, not Known issues).
- Each bullet is one concise, specific line. Keep values, part numbers, pin names, versions exactly.
- Never invent changes, numbers or test results that are not in the notes.
- Decisions that explain a change can be folded into the bullet as a short reason."""

SUMMARY_SYSTEM = """You summarise a person's diary entries for a period. Write in {language_name}.
Output Markdown only with these sections (omit empty ones):
## Overview  (3-5 sentences)
## Highlights  (bullets, with dates)
## Work & projects
## Recurring themes
## Open threads  (things the writer said they still need to do or decide)
Be faithful to the entries; do not invent, diagnose or give advice."""

TRANSLATE_SYSTEM = """Translate the following personal diary entry into {language_name}. Keep the tone and all details. Technical terms stay as they are. Output only the translation."""

LANG_NAMES = {"en": "English", "fa": "Persian (Farsi)"}
