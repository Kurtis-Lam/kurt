"""Kurt's notebooks: each notebook is a chat that keeps its own small notes (reminders, deadlines, facts)."""
import datetime
import json
import re
import threading
import time
from pathlib import Path

LEGACY_FILE = Path.home() / ".kurt" / "notebook.json"
MAX_NOTES = 200
MAX_TEXT = 500
MAX_NAME = 60

_LOCK = threading.RLock()

ACTION_RE = re.compile(
    r"^[ \t]*@@@[ \t]*NOTE[ \t]+(ADD|UPDATE|DONE|DELETE)\b[ \t]*([^\n]*)"
    r"((?:\n(?![ \t]*@@@)[^\n]*)*)(?:\n[ \t]*@@@[ \t]*END[ \t]*)?",
    re.I | re.M,
)
_PROTECTED_RE = re.compile(
    r"```.*?```|@@@[ \t]*(?:WRITE|EDIT|AGENT_WRITE)\b.*?(?:@@@[ \t]*END\b|\Z)", re.I | re.S
)
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MONTH_NAMES_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMY_MONTH_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + _MONTH_NAMES_RE + r")\.?,?\s+(\d{4})\b", re.I
)
_MDY_MONTH_RE = re.compile(
    r"\b(" + _MONTH_NAMES_RE + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I
)
_DMY_NUM_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})\b")


def extract_dates(text):
    """Return sorted unique datetime.date objects found as explicit full dates in note text."""
    raw = str(text or "")
    found = set()
    for y, m, d in _ISO_DATE_RE.findall(raw):
        try:
            found.add(datetime.date(int(y), int(m), int(d)))
        except ValueError:
            pass
    for d, mon, y in _DMY_MONTH_RE.findall(raw):
        try:
            found.add(datetime.date(int(y), _MONTHS[mon.lower()], int(d)))
        except (ValueError, KeyError):
            pass
    for mon, d, y in _MDY_MONTH_RE.findall(raw):
        try:
            found.add(datetime.date(int(y), _MONTHS[mon.lower()], int(d)))
        except (ValueError, KeyError):
            pass
    for d, m, y in _DMY_NUM_RE.findall(raw):
        year = int(y)
        if year < 100:
            year += 2000
        try:
            found.add(datetime.date(year, int(m), int(d)))
        except ValueError:
            pass
    return sorted(found)


def is_expired(note, today=None):
    """True if a note mentions explicit date(s) and its latest date is before today."""
    if not isinstance(note, dict):
        return False
    dates = extract_dates(note.get("text"))
    if not dates:
        return False
    return dates[-1] < (today or datetime.date.today())


def prune_expired(chat, today=None):
    """Remove notes whose latest explicit date has passed. Returns the removed notes."""
    if not is_notebook(chat):
        return []
    cutoff = today or datetime.date.today()
    with _LOCK:
        notes = _notes(chat)
        removed = [n for n in notes if is_expired(n, cutoff)]
        if removed:
            chat["notebook"]["notes"] = [n for n in notes if not is_expired(n, cutoff)]
        return removed


def clean_name(name):
    name = " ".join(str(name or "").split())[:MAX_NAME]
    if not name:
        raise ValueError("A notebook needs a name.")
    return name


def new_state():
    return {"notes": []}


def is_notebook(chat):
    return isinstance(chat, dict) and isinstance(chat.get("notebook"), dict)


def _notes(chat):
    if not is_notebook(chat):
        raise ValueError("This chat is not a notebook.")
    notes = chat["notebook"].get("notes")
    if not isinstance(notes, list):
        notes = chat["notebook"]["notes"] = []
    return notes


def notes_of(chat):
    if not is_notebook(chat):
        return []
    with _LOCK:
        return sorted((dict(n) for n in _notes(chat) if isinstance(n, dict) and "id" in n), key=lambda n: n["id"])


def _clean_text(text):
    return " ".join(str(text or "").split())[:MAX_TEXT]


def _find(notes, note_id):
    try:
        wanted = int(str(note_id).strip().lstrip("#"))
    except ValueError:
        raise ValueError("A note number is required.")
    for note in notes:
        if note.get("id") == wanted:
            return note
    raise ValueError("There is no note #{}.".format(wanted))


def add(chat, text):
    text = _clean_text(text)
    if not text:
        raise ValueError("A note cannot be empty.")
    with _LOCK:
        notes = _notes(chat)
        for note in notes:
            if not note.get("done") and str(note.get("text", "")).casefold() == text.casefold():
                return note
        if len(notes) >= MAX_NOTES:
            raise ValueError("The notebook is full. Delete some notes first.")
        note = {"id": max((n.get("id", 0) for n in notes), default=0) + 1, "text": text,
                "done": False, "updated": time.time()}
        notes.append(note)
        return note


def update(chat, note_id, text=None, done=None):
    with _LOCK:
        note = _find(_notes(chat), note_id)
        if text is not None and _clean_text(text):
            note["text"] = _clean_text(text)
        if done is not None:
            note["done"] = bool(done)
        note["updated"] = time.time()
        return note


def delete(chat, note_id):
    with _LOCK:
        notes = _notes(chat)
        note = _find(notes, note_id)
        notes.remove(note)
        return note


def describe(note):
    return "#{} {}".format(note["id"], note["text"])


def _with_date(text, date):
    if not date or date in text:
        return text
    try:
        day = datetime.date.fromisoformat(date)
    except ValueError:
        return text
    return "{} ({})".format(text, day.strftime("%a %d %b %Y")).strip()


def apply_actions(chat, reply):
    """Run the NOTE blocks in a model reply on this notebook and return (ok, message) for each one."""
    if not is_notebook(chat):
        return []
    searchable = _PROTECTED_RE.sub("", str(reply or "").replace("\r\n", "\n"))
    results = []
    for match in ACTION_RE.finditer(searchable):
        verb = match.group(1).upper()
        args = match.group(2).split()
        body = match.group(3).strip()
        try:
            if verb == "ADD":
                date = args.pop(0) if args and _DATE_RE.fullmatch(args[0]) else ""
                results.append((True, "Added " + describe(add(chat, _with_date(body or " ".join(args), date)))))
                continue
            note_id = args.pop(0) if args else ""
            if verb == "UPDATE":
                date = args.pop(0) if args and (args[0] == "-" or _DATE_RE.fullmatch(args[0])) else ""
                text = body or " ".join(args)
                results.append((True, "Updated " + describe(update(chat, note_id, text=_with_date(text, date) if text else None))))
            elif verb == "DONE":
                results.append((True, "Completed " + describe(update(chat, note_id, done=True))))
            else:
                results.append((True, "Deleted " + describe(delete(chat, note_id))))
        except (ValueError, OSError) as exc:
            results.append((False, "Notebook change failed: {}".format(exc)))
    return results


def remove_actions(reply):
    """Strip NOTE blocks from a reply, leaving code fences and file contents untouched."""
    text = str(reply or "").replace("\r\n", "\n")
    kept, position = [], 0
    for protected in _PROTECTED_RE.finditer(text):
        kept.append(ACTION_RE.sub("", text[position:protected.start()]))
        kept.append(protected.group(0))
        position = protected.end()
    kept.append(ACTION_RE.sub("", text[position:]))
    return "".join(kept).strip()


def prompt_text(chat):
    if not is_notebook(chat):
        return ""
    today = datetime.date.today()
    prune_expired(chat, today)
    notes = notes_of(chat)
    dated, undated = [], []
    for n in notes:
        dates = extract_dates(n.get("text"))
        status = "done" if n.get("done") else "open"
        if dates:
            dated.append((dates[0], n["id"], "#{} [{}] [{}] {}".format(n["id"], status, dates[0].isoformat(), n["text"])))
        else:
            undated.append("#{} [{}] {}".format(n["id"], status, n["text"]))
    dated.sort(key=lambda item: (item[0], item[1]))
    lines = [item[2] for item in dated] + undated
    return (
        "\n\nKURT NOTEBOOK \"" + str(chat.get("title") or "Notebook") + "\" (your memory for this chat only, shown to the user).\n"
        "Today is " + today.strftime("%A %Y-%m-%d") + ".\n"
        "When the user tells you about a quiz, test, deadline, plan, preference or anything else worth "
        "remembering, or asks you to remember, change, finish or forget something, emit the matching block "
        "and also answer in plain text:\n"
        "@@@ NOTE ADD\nshort note text\n@@@ END\n"
        "@@@ NOTE UPDATE 3\nnew note text\n@@@ END\n"
        "@@@ NOTE DONE 3\n@@@ END\n"
        "@@@ NOTE DELETE 3\n@@@ END\n"
        "Rules for notes:\n"
        "- Note numbers (#1, #2, ...) are permanent IDs and NEVER shift when another note is deleted. "
        "To delete multiple notes, emit one NOTE DELETE block per distinct ID (for example DELETE 1 and DELETE 2).\n"
        "- Notes whose latest date is before today are automatically removed from the notebook.\n"
        "- Write every date inside the note text in full with the year (for example 18 December 2026).\n"
        "- When something already in the notebook changes, UPDATE that ID instead of adding a duplicate.\n"
        "- Only record what the user said themselves. Never store passwords or API keys.\n"
        "- The list below is the ONLY source of truth for saved notes. Never write fake \"- 📓 Added/Updated/Deleted\" "
        "lines in plain text; Kurt appends those automatically after real NOTE blocks execute.\n"
        "Saved notes (dated notes soonest first, then undated):\n" + ("\n".join(lines) or "(empty)")
    )


def legacy_notes():
    """Notes saved by versions before 0.8.0 in ~/.kurt/notebook.json, converted to the current format."""
    with _LOCK:
        if not LEGACY_FILE.exists():
            return []
        try:
            data = json.loads(LEGACY_FILE.read_text(encoding="utf-8"))
            old = [item for item in data["notes"] if isinstance(item, dict)]
        except (OSError, ValueError, KeyError, TypeError):
            return []
    notes = []
    for item in old:
        text = _clean_text(item.get("text"))
        if not text:
            continue
        due = str(item.get("due") or "")
        notes.append({"id": len(notes) + 1, "text": _clean_text(_with_date(text, due)),
                      "done": bool(item.get("done")), "updated": float(item.get("updated") or time.time())})
    return notes[:MAX_NOTES]


def retire_legacy_file():
    with _LOCK:
        try:
            LEGACY_FILE.replace(LEGACY_FILE.with_name(LEGACY_FILE.name + ".migrated"))
        except OSError:
            pass