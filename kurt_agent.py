"""Kurt agent mode.

How a request is handled
------------------------
1. LEAD. Every message sent in Agent mode goes straight to the lead, which
   always runs as the orchestrator. There is no pre-check that decides whether
   Agent mode is "really" needed: if the person selected Agent mode, it is used.
2. TEAM. The lead writes one self-contained brief per agent (SPAWN). Every
   independent agent is launched at the same moment; an agent that really
   needs another's output is queued (``needs:``) and starts automatically,
   with that report, as soon as its dependency is done.
3. SEPARATE CONTEXTS. Every agent, the lead included, has a private context:
   its own brief, notes, message log and model history. Nothing is shared
   through a common prompt. The only way one agent learns what another knows
   or did is by chatting (SAY). The project folder is the one shared thing
   (like a shared repository): any agent may LIST and READ it, but it is never
   pushed into anyone's context.

Everything runs in background threads, retries failed or rate-limited model
calls after one minute, and stays reachable: the user can message the lead at
any time and receive an answer while the team keeps working.

Runs are finite by default: the lead ends the run with FINISH once the goal is
met and verified. Continuous mode (a switch in the UI, or the user asking for
it in words) keeps the team working until the user stops it.

Guard rails enforced by code, not just by prompts:

* runaway or repeating model output is detected while it streams, aborted,
  discarded and retried with a correction;
* tool results written by the model itself are cut off and never executed;
* DONE needs evidence (real tool use) and may not cite files that do not exist;
* an existing file cannot be overwritten before the agent has read it;
* agents may only read inside the project workspace;
* duplicate, flooding and ping-pong messages are suppressed;
* repeated identical actions are flagged, then the agent is marked BLOCKED;
* FINISH is refused while teammates work or before the final state has been
  verified by someone other than its author.

The module uses only the Python standard library. All Kurt services (model
routing, workspace files, commands, approvals, usage) are reached through the
``host`` object, which is the KurtWebApp instance.
"""

import concurrent.futures
import difflib
import hashlib
import json
import os
import re
import threading
import time
import uuid
from collections import deque, namedtuple
from pathlib import Path

try:
    from kurt_sandbox import parse_tty_keys
except ImportError:
    def parse_tty_keys(text):
        return list(str(text or "").replace(" ", ""))

RETRY_SECONDS = 60
MAX_SUBAGENTS = 8
MAX_EVENTS = 4000
MAX_CHANNEL = 400
MAX_ENTRIES = 80
MAX_ACTIVITY = 800
MAX_HISTORY = 14
MAX_TOOL_ROUNDS = 30
LEAD_TOOL_ROUNDS = 6
LEAD_SOLO_ROUNDS = 24
RETRY_STEPS = (8, 15, 30, 60)
CONTINUE_REASON = "continuing your last turn"
LEAD_HEARTBEAT = 90
GENERATION_TOKENS = 6144
QUICK_REPLY_TOKENS = 1024
APPROVAL_TIMEOUT = 1800
RESULT_LIMIT = 12000
READ_LIMIT = 30000
EVENT_TEXT_LIMIT = 6000
PERSIST_INTERVAL = 3.0

MAX_ACTIONS_PER_TURN = 12
MAX_DEGENERATE_STRIKES = 3
MAX_NUDGES = 2
MAX_REPEAT_ACTIONS = 3
MAX_LOOP_WARNINGS = 2
MAX_DONE_REJECTS = 2
MAX_FINISH_REJECTS = 3
REASONING_CHAR_LIMIT = 24000
POST_WINDOW = 60.0
POST_LIMIT = 8
PINGPONG_LIMIT = 6
DUPLICATE_RATIO = 0.88
STALL_SECONDS = 420
IDLE_REVIEW_LIMIT = 3
MAX_AUTO_RECOVERIES = 3
LEAD_BLOCK_PUSHES = 3
BLOCK_REVIEW_LIMIT = 12
BLOCK_HEARTBEAT = 20
FILE_SCAN_LIMIT = 400
FILE_LIST_LIMIT = 60
SCAN_DEPTH = 5
TTY_TIMEOUT = 10
DEFAULT_TEMPERATURE = 0.2
RETRY_TEMPERATURE = 0.55
TASK_LIMIT = 4000
NOTES_LIMIT = 40
MAILBOX_LIMIT = 40
CONTEXT_MESSAGES = 14
IDLE_WAKE_SECONDS = 20
READ_ONLY_VERBS = ("READ", "LIST", "SEARCH")
MUTATING_VERBS = ("WRITE", "RUN")
RESERVED_NAMES = {"lead", "user", "human", "all", "everyone", "team", "system", "*"}

EXTRACT_COMMAND_RE = re.compile(r"^\s*(?:cd\s+\S+\s*&&\s*)?(?:unzip|7z[a]?\s+x|7z[a]?\s+e|unrar\s+x|tar\s+-?[a-zA-Z]*x[a-zA-Z]*)\b")


def is_extract_command(command):
    """True for a command that only unpacks an archive the user supplied (not a deliverable the team wrote)."""
    text = str(command or "").strip()
    if not text or "\n" in text:
        return False
    parts = [part for part in re.split(r"\s*(?:&&|;)\s*", text) if part]
    return bool(parts) and all(EXTRACT_COMMAND_RE.match(part) or re.match(r"^\s*(?:ls|cat|head|tail|wc|echo|find)\b", part) for part in parts) \
        and any(EXTRACT_COMMAND_RE.match(part) for part in parts)


THINK_TAG_RE = re.compile(r"<(/)?think(?:ing)?>", re.I)
STRAY_CLOSE_RE = re.compile(r"</think(?:ing)?>", re.I)
RATE_LIMIT_RE = re.compile(r"429|rate.?limit|quota|overload|too many|capacity|throttl", re.I)
BLOCK_START_RE = re.compile(r"^\s*@@@\s*([A-Za-z_]+)\b[ \t]*(.*)$")
BLOCK_END_RE = re.compile(r"^\s*@@@\s*END\b", re.I)
VERBS = {"SPAWN", "ASSIGN", "RETIRE", "PLAN", "WAIT", "SAY", "NOTE", "DONE", "BLOCKED", "FINISH",
         "READ", "LIST", "WRITE", "RUN", "SEARCH"}
LEAD_ONLY = {"SPAWN", "ASSIGN", "RETIRE", "PLAN", "WAIT", "FINISH"}
WORKER_ONLY = {"DONE", "BLOCKED"}
TOOL_VERBS = {"READ", "LIST", "WRITE", "RUN", "SEARCH"}
LEAD_FORBIDDEN = {"WRITE", "RUN", "SEARCH"}
LEAD_FORBIDDEN_NOTICE = ("[{verb} rejected] You are the lead: you only decide who does what. You never write files, run commands or search. "
                         "SPAWN an agent (or ASSIGN an existing one) with a complete, self-contained brief for this work, then WAIT for its report.")
LEAD_HIDDEN_SYNTAX = ("- WRITE ", "- RUN", "- SEARCH ", "- You DO have a terminal", "- Helper scripts")
WORKING_STATES = ("working", "waiting", "retrying")
PENDING_STATES = WORKING_STATES + ("queued",)
SETTLED_STATES = ("done", "retired", "finished")
NEEDS_RE = re.compile(r"^\s*(?:needs|after|depends[ _-]?on)\s*[:=]\s*(.*)$", re.I)

FABRICATED_RE = re.compile(
    r"^\s*(?:TOOL\s+RESULTS?\s*:|NEW\s+MESSAGES\s+FOR\s+YOU\s*:|SHARED\s+CONTEXT\b|</?(?:tool_response|tool_result|function_results?)>"
    r"|\[(?:READ|LIST)\s+\S"
    r"|\[(?:READ|LIST|WRITE|RUN|SEARCH|SPAWN|ASSIGN|RETIRE|DONE|BLOCKED|FINISH|SAY|NOTE|PLAN|WAIT)\s+"
    r"(?:result|results|ok|succeeded|failed|rejected|declined|held|suppressed|ignored|for:)\b)",
    re.I)
RESULT_RE = re.compile(r"^\W*RESULT\s*:\s*(PASS|FAIL|PARTIAL)\b", re.I | re.M)

CONTINUOUS_ON_RE = re.compile(
    r"\b(?:run|runs|running|work|works|working|operate|keep\s+(?:going|working|running)|go\s+on|stay\s+(?:on|running|active))\b"
    r"[^.\n]{0,25}?\b(?:continuous(?:ly)?|non-?stop|forever|indefinitely|24\s*/\s*7)\b"
    r"|\b(?:continuous(?:ly)?|non-?stop|always[- ]on)\s+(?:mode|agents?|run|running)\b"
    r"|\bnever\s+stop\b|\buntil\s+i\s+(?:tell|ask|say|stop)\b", re.I)
CONTINUOUS_OFF_RE = re.compile(
    r"\b(?:stop\s+when\s+(?:it\s+is\s+|it'?s\s+|you\s+are\s+|you'?re\s+)?(?:done|finished|complete)"
    r"|(?:turn|switch)\s+off\s+continuous|not\s+continuous|stop\s+continuous|no\s+longer\s+continuous"
    r"|finish\s+and\s+stop)\b", re.I)

Action = namedtuple("Action", "verb args body closed")


class StopRequested(Exception):
    pass


def clip(text, limit):
    text = str(text or "")
    if len(text) <= limit:
        return text
    return text[:limit] + "\n… [truncated {} characters]".format(len(text) - limit)


def _short(text, limit):
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "\u2026"


def clip_tail(text, limit):
    text = str(text or "")
    if len(text) <= limit:
        return text
    return "… " + text[-limit:]


def slug(value, fallback="agent"):
    value = re.sub(r"[^A-Za-z0-9_-]+", "-", str(value or "").strip()).strip("-_")
    return (value or fallback)[:24]


def detect_continuous(text):
    """True or False when the user clearly asks for (or against) continuous running, else None."""
    text = str(text or "")
    on, off = bool(CONTINUOUS_ON_RE.search(text)), bool(CONTINUOUS_OFF_RE.search(text))
    if on == off:
        return None
    return on


def split_needs(body):
    """(names this brief waits for, brief without the 'needs:' line). The line may be the first or last line of the body."""
    lines = str(body or "").strip().split("\n")
    needs = []
    for position in (0, -1):
        if not lines:
            break
        match = NEEDS_RE.match(lines[position])
        if match:
            needs = [slug(part, "") for part in re.split(r"[,;\s]+", match.group(1)) if part.strip()]
            del lines[position]
            break
    return [name for name in dict.fromkeys(needs) if name], "\n".join(lines).strip()


def list_workspace(root, limit=FILE_LIST_LIMIT):
    """Bounded walk of a folder: ([(relative path, size, mtime_ns)], truncated). Used by the live file view."""
    items, truncated = [], False
    root = str(root or "")
    if not root or not os.path.isdir(root):
        return items, truncated
    skip = {"node_modules", "__pycache__", "venv", "env", "site-packages", "dist", "build", "target"}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        dirnames[:] = [] if depth >= SCAN_DEPTH else sorted(d for d in dirnames if not d.startswith(".") and d not in skip)
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            full = os.path.join(dirpath, name)
            try:
                stat = os.lstat(full)
            except OSError:
                continue
            rel = name if rel_dir == "." else os.path.join(rel_dir, name)
            items.append((rel.replace(os.sep, "/"), stat.st_size, stat.st_mtime_ns))
            if len(items) >= limit:
                return items, True
    return items, truncated


# ---------------------------------------------------------------------------
# Parsing model output
# ---------------------------------------------------------------------------

FUNC_CALL_RE = re.compile(r"<function=\s*([A-Za-z_][\w.-]*)\s*>(.*?)(?:</function>|\Z)", re.S | re.I)
FUNC_PARAM_RE = re.compile(r"<parameter=\s*([A-Za-z_][\w.-]*)\s*>\s*(.*?)\s*(?:</parameter>|(?=<parameter=)|\Z)", re.S | re.I)
WRAPPER_TAG_RE = re.compile(
    r"</?\s*(?:[A-Za-z0-9]+_)?(?:tool_calls?|function_calls?|calls|tool_use|tool_code|function|parameter|invoke|arg_key|arg_value)\b[^>]*>", re.I)
ARG_TAG_RE = re.compile(r"</?\s*arg_(?:key|value)\s*>", re.I)
ARG_PAIR_RE = re.compile(r"<arg_key>\s*(.*?)\s*</arg_key>\s*<arg_value>\s*(.*?)\s*(?:</arg_value>|(?=<arg_key>)|\Z)", re.S | re.I)
SPECIAL_TOKEN_RE = re.compile(r"<\|[^|<>\n]{1,48}\|>")
DSML_PREFIX_RE = re.compile(r"<[\u200b\s]*(/?)[\u200b\s]*[\uff5c|]\s*DSML\s*[\uff5c|]\s*(?=[A-Za-z])", re.I)
INVOKE_RE = re.compile(r"<invoke\s+name\s*=\s*[\"']([^\"']+)[\"']\s*>(.*?)(?:</invoke\s*>|(?=<invoke\s)|\Z)", re.S | re.I)
NAMED_PARAM_RE = re.compile(r"<parameter\s+name\s*=\s*[\"']([^\"']+)[\"'][^>]*>\s*(.*?)\s*(?:</parameter\s*>|(?=<parameter\s)|\Z)", re.S | re.I)
# Tool-call dialects other than '@@@' that models fall back on:
#   <|tool_call_begin|> RUN ls <|tool_call_end|>            (Kimi / DeepSeek style special tokens)
#   <dots_function_call> ls -la \n\n description </...>      (a bare command, optionally followed by a description)
TOKEN_CALL_RE = re.compile(
    r"<\|tool_call_(?:begin|start)\|>(.*?)(?:<\|tool_call_end\|>|(?=<\|tool_call_(?:begin|start)\|>)|\Z)", re.S | re.I)
TAG_CALL_RE = re.compile(
    r"<((?:[A-Za-z0-9]+_)?(?:function_call|tool_call|tool_use|tool_code))\s*>(.*?)(?:</\1\s*>|(?=<\1\s*>)|\Z)", re.S | re.I)
FOREIGN_MARKER_RE = re.compile(r"DSML|<invoke\s|<\|tool_call_(?:begin|start)\|>|<(?:[A-Za-z0-9]+_)?(?:function_call|tool_call|tool_use|tool_code)\s*>|<function\b", re.I)
FENCE_RE = re.compile(r"```[A-Za-z0-9_-]*[ \t]*\n(.*?)\n[ \t]*```", re.S)
FENCED_TOOL_LINE_RE = re.compile(r"^\s*(RUN|READ|LIST|SEARCH)[ \t]+(\S.*?)\s*$")
FUNC_ALIASES = {
    "READ_FILE": "READ", "VIEW": "READ", "CAT": "READ", "OPEN": "READ",
    "LIST_DIR": "LIST", "LIST_FILES": "LIST", "LS": "LIST", "LIST_DIRECTORY": "LIST",
    "WRITE_FILE": "WRITE", "CREATE_FILE": "WRITE", "SAVE_FILE": "WRITE",
    "RUN_COMMAND": "RUN", "BASH": "RUN", "SHELL": "RUN", "EXEC": "RUN", "EXECUTE": "RUN",
    "WEB_SEARCH": "SEARCH", "SEND_MESSAGE": "SAY", "MESSAGE": "SAY", "REPORT": "SAY",
}
PARAM_NAMES = {
    "path": ("path", "file", "file_path", "filepath", "filename", "directory", "dir", "target", "name"),
    "query": ("query", "q", "search", "text"),
    "content": ("content", "file_text", "contents", "body", "text", "data"),
    "command": ("command", "cmd", "body", "script"),
    "target": ("target", "to", "recipient", "agent", "name"),
    "message": ("body", "message", "text", "content", "msg"),
    "key": ("key", "name", "title", "topic"),
    "note": ("body", "value", "text", "content", "note"),
    "summary": ("summary", "body", "text", "content", "result"),
    "name": ("name", "agent", "target", "id"),
    "role": ("role", "title", "type"),
    "mission": ("mission", "body", "task", "instructions", "instruction", "text", "content", "prompt"),
    "plan": ("plan", "body", "text", "content"),
    "seconds": ("seconds", "duration", "time", "delay", "value"),
}


def _param(params, kind):
    for key in PARAM_NAMES[kind]:
        if key in params and str(params[key]).strip():
            return str(params[key])
    return ""


def _oneline(value):
    return " ".join(str(value or "").split())


def _guess_verb(params):
    """Which action an unknown tool name most likely meant, judging by its parameters ('' when unclear)."""
    keys = set(params)
    if keys & {"command", "cmd", "script"}:
        return "RUN"
    if keys & {"query", "q"}:
        return "SEARCH"
    path = next((str(params[key]).strip() for key in ("path", "file", "file_path", "filepath", "filename", "directory", "dir") if key in params), "")
    if path and keys & {"content", "contents", "file_text", "text", "data"}:
        return "WRITE"
    if path:
        return "LIST" if path.endswith(("/", "\\")) else "READ"
    return ""


def _function_to_block(name, raw_params):
    verb = re.sub(r"[^A-Za-z_]", "_", name).upper()
    verb = FUNC_ALIASES.get(verb, verb)
    params = {key.lower(): value for key, value in raw_params}
    if verb not in VERBS:
        verb = _guess_verb(params)
        if verb not in VERBS:
            return ""
    if verb in ("READ", "LIST"):
        args, body = _oneline(_param(params, "path")), ""
    elif verb == "SEARCH":
        args, body = _oneline(_param(params, "query")), ""
    elif verb == "WRITE":
        args, body = _oneline(_param(params, "path")), _param(params, "content")
    elif verb == "RUN":
        args, body = "", _param(params, "command")
    elif verb == "SAY":
        args, body = _oneline(_param(params, "target")) or "all", _param(params, "message")
    elif verb == "NOTE":
        args, body = _oneline(_param(params, "key")), _param(params, "note")
    elif verb in ("DONE", "BLOCKED", "FINISH"):
        args, body = "", _param(params, "summary")
    elif verb == "SPAWN":
        name_value = _oneline(_param(params, "name")) or "agent"
        role_value = _oneline(_param(params, "role")) or "Specialist"
        args, body = "{} | {}".format(name_value, role_value), _param(params, "mission")
    elif verb == "ASSIGN":
        args, body = _oneline(_param(params, "name")), _param(params, "mission")
    elif verb == "RETIRE":
        args, body = _oneline(_param(params, "name")), ""
    elif verb == "PLAN":
        args, body = "", _param(params, "plan")
    else:
        args, body = _oneline(_param(params, "seconds")), ""
    return "@@@ {} {}\n{}\n@@@ END".format(verb, args, body).replace("@@@ {} \n".format(verb), "@@@ {}\n".format(verb), 1)


def _block_text(verb, first, rest=""):
    first, rest = str(first or "").strip(), str(rest or "").strip("\n")
    head = "@@@ {} {}".format(verb, first).rstrip()
    return "{}\n{}\n@@@ END".format(head, rest) if rest.strip() else head + "\n@@@ END"


def _shell_block(inner):
    """A bare command, optionally followed by a blank line and a one-line description of it."""
    paragraphs = [part.strip("\n") for part in re.split(r"\n[ \t]*\n", inner.strip()) if part.strip()]
    if not paragraphs:
        return ""
    if len(paragraphs) > 1 and "\n" not in paragraphs[-1].strip() and len(paragraphs[-1]) <= 160:
        paragraphs = paragraphs[:-1]
    return _block_text("RUN", "", "\n\n".join(paragraphs))


def _foreign_call_to_block(inner):
    """Convert the inside of one non-@@@ tool call to an @@@ block ('' when it holds nothing to run)."""
    inner = SPECIAL_TOKEN_RE.sub(lambda m: "\x00" if "argument_begin" in m.group(0) else "", str(inner or "")).strip()
    if not inner:
        return ""
    if re.search(r"^\s*@@@\s*[A-Za-z_]+", inner, re.M):
        return ARG_TAG_RE.sub("", inner)
    pairs = [(item.group(1), item.group(2)) for item in ARG_PAIR_RE.finditer(inner)]
    if pairs:
        name = re.sub(r"^functions?\.|:\d+$", "", re.split(r"<arg_key>", inner, maxsplit=1, flags=re.I)[0].strip())
        block = _function_to_block(name, pairs)
        if block:
            return block
    inner = ARG_TAG_RE.sub("", inner).strip()
    if not inner:
        return ""
    if "\x00" in inner:
        name, _sep, argument = inner.partition("\x00")
        name = re.sub(r"^functions?\.|:\d+$", "", name.strip())
        try:
            data = json.loads(argument.strip())
        except ValueError:
            data = None
        if isinstance(data, dict):
            return _function_to_block(name, list(data.items()))
        inner = (name + " " + argument).strip()
    if inner.startswith("{"):
        try:
            data = json.loads(inner)
        except ValueError:
            data = None
        if isinstance(data, dict):
            name = data.get("name") or data.get("tool") or data.get("function")
            arguments = data.get("arguments") or data.get("parameters") or data.get("args") or {}
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except ValueError:
                    arguments = {"command": arguments}
            if isinstance(name, str) and isinstance(arguments, dict):
                return _function_to_block(name, list(arguments.items()))
    match = re.match(r"^([A-Za-z_]+)\b[ \t]*(.*)$", inner, re.S)
    if match and match.group(1).isupper():
        # Only an UPPERCASE first word is a verb: a lowercase 'ls' or 'cat' is a shell command, not LIST or READ.
        verb = FUNC_ALIASES.get(match.group(1), match.group(1))
        if verb in VERBS:
            first, _sep, rest = match.group(2).partition("\n")
            return _block_text(verb, first, rest)
    return _shell_block(inner)


def _fenced_tool_lines(text):
    """A code fence holding only 'RUN cmd' / 'READ path' lines is an action the model forgot to wrap in '@@@'."""
    if re.search(r"^\s*@@@\s*[A-Za-z_]+", text, re.M):
        return text

    def convert(match):
        lines = [line for line in match.group(1).split("\n") if line.strip()]
        found = [FENCED_TOOL_LINE_RE.match(line) for line in lines]
        if not lines or not all(found):
            return match.group(0)
        return "\n" + "\n".join(_block_text(item.group(1), item.group(2)) for item in found) + "\n"

    return FENCE_RE.sub(convert, text)


def normalize_function_calls(text):
    """Rewrite foreign tool-call syntaxes (<function=..>, <|tool_call_begin|>, <dots_function_call>, fenced RUN lines) as @@@ blocks."""
    text = str(text or "")
    if FOREIGN_MARKER_RE.search(text):
        def convert(match):
            params = [(item.group(1), item.group(2)) for item in FUNC_PARAM_RE.finditer(match.group(2))]
            return "\n" + _function_to_block(match.group(1), params) + "\n"

        text = FUNC_CALL_RE.sub(convert, text)
        if "DSML" in text:
            text = DSML_PREFIX_RE.sub(r"<\1", text)
        if "<invoke" in text.lower():
            def invoke(match):
                params = [(item.group(1), item.group(2)) for item in NAMED_PARAM_RE.finditer(match.group(2))]
                return "\n" + _function_to_block(match.group(1), params) + "\n"

            text = INVOKE_RE.sub(invoke, text)
        text = TOKEN_CALL_RE.sub(lambda m: "\n" + _foreign_call_to_block(m.group(1)) + "\n", text)
        text = TAG_CALL_RE.sub(lambda m: "\n" + _foreign_call_to_block(m.group(2)) + "\n", text)
        text = SPECIAL_TOKEN_RE.sub("", text)
    if "arg_" in text:
        text = ARG_TAG_RE.sub("", text)
    if "```" in text:
        text = _fenced_tool_lines(text)
    return text


def strip_markup(text):
    """Remove leftover tool-call tags, empty code fences and stray @@@ lines from text meant for people."""
    text = DSML_PREFIX_RE.sub(r"<\1", str(text or ""))
    text = SPECIAL_TOKEN_RE.sub("", WRAPPER_TAG_RE.sub("", text))
    lines = [line for line in text.split("\n") if not BLOCK_END_RE.match(line)]
    text = "\n".join(lines)
    text = re.sub(r"```[A-Za-z0-9_-]*[ \t]*\n?\s*```", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _bare_opener(lines, index):
    """A line like 'READ game.js' (the model forgot '@@@') that is closed by a later '@@@ END'."""
    match = re.match(r"^\s*([A-Z]{3,7})\b[ \t]*(.*)$", lines[index])
    if not match or match.group(1) not in VERBS:
        return None
    for probe in range(index + 1, len(lines)):
        if BLOCK_END_RE.match(lines[probe]):
            return match.group(1), match.group(2).strip()
        if BLOCK_START_RE.match(lines[probe]):
            return None
    return None


class Turn:
    """One parsed model reply."""

    def __init__(self, prose, actions, fabricated, clean):
        self.prose = prose
        self.actions = actions
        self.fabricated = fabricated
        self.clean = clean


def parse_turn(text):
    """Split a model reply into commentary, action blocks and fabricated-result detection.

    Everything after a line that imitates a tool result is invented by the model: it is cut off,
    so neither the fake result nor any action that depends on it is ever executed.
    """
    lines = normalize_function_calls(text).split("\n")
    prose, actions = [], []
    fabricated = False
    index = 0
    cut = len(lines)
    while index < len(lines):
        match = BLOCK_START_RE.match(lines[index])
        verb = args = None
        if match and match.group(1).upper() in VERBS:
            verb, args = match.group(1).upper(), match.group(2).strip()
        else:
            bare = _bare_opener(lines, index) if not match else None
            if bare:
                verb, args = bare
        if verb:
            body, closed = [], False
            index += 1
            while index < len(lines):
                if BLOCK_END_RE.match(lines[index]):
                    index += 1
                    closed = True
                    break
                nxt = BLOCK_START_RE.match(lines[index])
                if nxt and nxt.group(1).upper() in VERBS:
                    closed = True
                    break
                body.append(lines[index])
                index += 1
            actions.append(Action(verb, args, "\n".join(body), closed))
        elif FABRICATED_RE.match(lines[index]):
            fabricated = True
            cut = index
            break
        else:
            prose.append(lines[index])
            index += 1
    return Turn(strip_markup("\n".join(prose)), actions, fabricated, "\n".join(lines[:cut]).strip())


def parse_actions(text):
    """Split model output into (prose, [(verb, args, body)])."""
    turn = parse_turn(text)
    return turn.prose, [(item.verb, item.args, item.body) for item in turn.actions]


def display_text(raw):
    """What a person should read of a model reply: the commentary, never action blocks or tool tags."""
    return parse_turn(raw).prose


LIVE_LABELS = {
    "WRITE": "Writing {a}", "READ": "Reading {a}", "LIST": "Listing {a}", "RUN": "Preparing a command",
    "SEARCH": "Searching the web", "SAY": "Messaging {a}", "NOTE": "Writing a note", "DONE": "Writing the report",
    "BLOCKED": "Reporting a blocker", "PLAN": "Updating the plan", "SPAWN": "Setting up {a}",
    "ASSIGN": "Briefing {a}", "RETIRE": "Retiring {a}", "WAIT": "Waiting", "FINISH": "Writing the final summary",
}


def live_activity(raw):
    """Describe the action block a model is still streaming, for the 'now' line of the UI."""
    open_block = None
    for line in normalize_function_calls(raw).split("\n"):
        match = BLOCK_START_RE.match(line)
        if match and match.group(1).upper() in VERBS:
            open_block = (match.group(1).upper(), match.group(2).strip())
        elif BLOCK_END_RE.match(line):
            open_block = None
    if not open_block:
        return ""
    verb, args = open_block
    subject = clip(args.split("|")[0].strip() or "…", 60)
    return LIVE_LABELS.get(verb, verb.title()).format(a=subject)


# ---------------------------------------------------------------------------
# Degenerate output detection
# ---------------------------------------------------------------------------

_INLINE_RE = re.compile(r"(.{2,160}?)\1{7,}", re.S)
_RUN_RE = re.compile(r"(\S)\1{199,}")


def _line_loop(text):
    lines = text.split("\n")
    usable = lines[:-1]
    count = len(usable)
    if count < 2:
        return None
    offsets, pos = [], 0
    for line in usable:
        offsets.append(pos)
        pos += len(line) + 1
    for period in (1, 2, 3, 4):
        if count < period * 2:
            continue
        block = usable[count - period:]
        index = count - period
        repeats = 1
        while index - period >= 0 and usable[index - period:index] == block:
            repeats += 1
            index -= period
        size = sum(len(line) + 1 for line in block)
        if not any(line.strip() for line in block):
            hit = repeats * period >= 40
        elif size <= 4:
            hit = repeats >= 100
        else:
            hit = repeats >= 6 and repeats * size >= 240
        if hit:
            return offsets[index]
    return None


def _inline_loop(text):
    window = text[-900:]
    base = len(text) - len(window)
    best = None
    run = _RUN_RE.search(window)
    if run:
        best = run.start()
    if "\n" not in window[-300:]:
        for match in _INLINE_RE.finditer(window):
            if len(match.group(0)) >= 240:
                best = match.start() if best is None else min(best, match.start())
                break
    return None if best is None else base + best


def find_loop(text):
    """Offset in text where a degenerate repeating run begins, or None."""
    found = [value for value in (_line_loop(text), _inline_loop(text)) if value is not None]
    return min(found) if found else None


class LoopGuard:
    """Watches a stream of text and trips once it degenerates into endless repetition."""

    TAIL = 2400
    STEP = 120

    def __init__(self):
        self.tail = ""
        self.total = 0
        self.since = 0
        self.start = None

    def feed(self, chunk):
        if self.start is not None:
            return True
        self.tail = (self.tail + chunk)[-self.TAIL:]
        self.total += len(chunk)
        self.since += len(chunk)
        if self.since < self.STEP:
            return False
        self.since = 0
        offset = find_loop(self.tail)
        if offset is None:
            return False
        self.start = max(0, self.total - len(self.tail) + offset)
        return True


class Generation(tuple):
    """(reasoning, answer) plus a ``degenerate`` flag naming the stream that looped, if any."""

    def __new__(cls, reasoning, answer, degenerate=""):
        obj = super().__new__(cls, (reasoning, answer))
        obj.degenerate = degenerate
        return obj


def split_stray_think(reasoning, answer):
    """Handle models that emit only a closing think tag."""
    match = None
    for match in STRAY_CLOSE_RE.finditer(answer):
        pass
    if match:
        reasoning = (reasoning + "\n" + answer[:match.start()]).strip()
        answer = answer[match.end():]
    return reasoning.strip(), answer.strip()


class ThinkSplitter:
    def __init__(self):
        self.in_think = False
        self.pend = ""

    def feed(self, text, final=False):
        out = []
        self.pend += text
        while True:
            tag = THINK_TAG_RE.search(self.pend)
            if tag:
                before = self.pend[:tag.start()]
                if before:
                    out.append(("reasoning" if self.in_think else "text", before))
                self.in_think = not bool(tag.group(1))
                self.pend = self.pend[tag.end():]
                continue
            hold = ""
            if not final:
                cut = self.pend.rfind("<")
                if cut != -1 and ">" not in self.pend[cut:] and len(self.pend) - cut < 12:
                    hold = self.pend[cut:]
                    self.pend = self.pend[:cut]
            if self.pend:
                out.append(("reasoning" if self.in_think else "text", self.pend))
            self.pend = hold
            break
        return out


# ---------------------------------------------------------------------------
# Claims about files
# ---------------------------------------------------------------------------

CLAIM_FILE_RE = re.compile(
    r"(?<![\w/.:\\-])((?:[\w.-]+/)*[\w-][\w.-]*\.(?:py|js|jsx|mjs|ts|tsx|html|htm|css|scss|json|md|txt|sh|bat|java|c|cc|cpp|h|hpp|rs|go|rb|php|yml|yaml|toml|csv|sql|xml|svg|lua|cs|kt|swift))\b",
    re.I)
DOMAIN_RE = re.compile(r"\.(?:com|org|net|io|dev|app|ai|co|edu|gov|me|xyz)$", re.I)
KNOWN_LIBS = {"node", "three", "p5", "d3", "vue", "react", "next", "express", "chart", "phaser", "pixi", "jquery",
              "angular", "svelte", "nuxt", "backbone", "ember", "alpine", "htmx", "lodash", "moment", "anime", "gsap",
              "tone", "howler", "matter", "babylon", "konva", "fabric", "leaflet", "mocha", "jest", "socket"}


def claimed_files(text):
    names = []
    for match in CLAIM_FILE_RE.finditer(str(text or "")):
        name = match.group(1)
        first = name.split("/")[0]
        if "/" in name and DOMAIN_RE.search(first):
            continue
        if "/" not in name and name.rsplit(".", 1)[0].lower() in KNOWN_LIBS:
            continue
        names.append(name)
    return list(dict.fromkeys(names))


# ---------------------------------------------------------------------------
# Model gate
# ---------------------------------------------------------------------------

class ModelGate:
    """Lets many agent threads generate at once while holding the app's model lock.

    The lock is taken when the first generation starts and released when the
    last one ends, from one dedicated holder thread, so normal chats can run
    whenever every agent is idle, waiting, or backing off.
    """

    def __init__(self, model_lock, on_acquire=None, on_release=None):
        self.model_lock = model_lock
        self.on_acquire = on_acquire
        self.on_release = on_release
        self.cond = threading.Condition()
        self.active = 0
        self.held = False
        self.thread = None

    def _ensure_thread(self):
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._holder, name="kurt-agent-gate", daemon=True)
            self.thread.start()

    def enter(self, should_abort=None):
        with self.cond:
            self.active += 1
            self._ensure_thread()
            self.cond.notify_all()
            while not self.held:
                if should_abort and should_abort():
                    self.active -= 1
                    self.cond.notify_all()
                    raise StopRequested()
                self.cond.wait(0.5)

    def exit(self):
        with self.cond:
            self.active = max(0, self.active - 1)
            self.cond.notify_all()

    def _holder(self):
        while True:
            with self.cond:
                while self.active == 0:
                    if not self.cond.wait(timeout=30) and self.active == 0:
                        self.thread = None
                        return
            self.model_lock.acquire()
            try:
                if self.on_acquire:
                    try:
                        self.on_acquire()
                    except Exception:
                        pass
                with self.cond:
                    self.held = True
                    self.cond.notify_all()
                    while self.active > 0:
                        self.cond.wait()
                    self.held = False
                    if self.on_release:
                        try:
                            self.on_release()
                        except Exception:
                            pass
            finally:
                self.model_lock.release()


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

COMMON_SYNTAX = """
ACTION BLOCKS
You act by writing action blocks. A block looks like this:
@@@ VERB arguments
optional body
@@@ END
Use ONLY this @@@ block format. Never write <function=...>, <parameter=...>, <tool_call>, JSON tool calls or any other tag-based call; they are not executed. Every block starts with @@@ VERB and ends with @@@ END.
Plain text outside blocks is a one-line private note that appears in your own panel and is delivered to no one. To tell anyone anything, use SAY. Keep notes to a sentence or two.

Verbs available to every agent:
- SAY <target>   Body is the message. Targets: lead, a teammate's name, all (every teammate: use it sparingly, each broadcast makes everyone spend a model call){user_target}. This is the ONLY way to tell another agent anything: they cannot see your thinking, notes, plan or history, and you cannot see theirs. Send a message when you need something, have a result, or a teammate needs to know an interface or decision. Make it self-contained and specific. No greetings, thanks or acknowledgements.
- NOTE <key>     Body is a note in YOUR OWN private memory. It is shown in your context every turn, even after older messages are dropped, and nobody else ever sees it. Keep facts you must not lose: contracts, file maps, decisions, results. Reusing a key overwrites it. To share something, SAY it.
- READ <path>    Read a text file. Paths resolve inside the project workspace.
- LIST <path>    List a folder. An empty path lists the project workspace.
- SEARCH <query> Search the web.
- WRITE <path>   Body is the complete new content of the file. Paths are relative to the project workspace. An existing file must be READ by you first.
- RUN            Body is one shell command, run in the project workspace. It runs without a terminal: no keyboard, no screen, and the command must finish by itself.
- RUN tty        For anything that needs a terminal (curses, input(), games, TUIs). Body is the command; optional extra line "KEYS: w a s d ENTER SPACE UP q" types those keys one by one. The program runs in a real 80x24 pseudo terminal and is stopped after about 10 seconds, and you get the final screen back. A game still running when it is stopped is normal: judge it by the screen. Typical test: RUN tty with "python3 game.py" and "KEYS: d d s q".

DELIVERABLE-FIRST RULES
- Identify the exact final result requested (for example a PNG, PDF, spreadsheet, website or source-code change) before doing the work. Optimise for that result, not for files that only help create it.
- Helper scripts, generated source files used only to create another deliverable, debug logs and intermediate assets are progress files, not final results. Put temporary work in a hidden .tmp/ folder and do not feature those files in your final report unless the human explicitly asked for source code.
- If the human asks for an image, create and verify the actual image file (.png, .jpg, etc.). Do not present the Python/JavaScript script that generated it as the result. Run the script, inspect the output, and report the image path. Apply this rule to every requested output format.
- Verify the final result exists, is non-empty, and has the requested format before claiming completion. Prefer opening or inspecting the actual result when the tools support it. If generation fails, say so instead of substituting an intermediate file.
- Keep final file lists focused on deliverables; do not mix progress files with the files the human needs to use.

GROUND RULES (the system checks these and refuses or cuts off violations)
- The project folder is shared with teammates and they may be writing files right now. Only read, edit or mention files that you saw in a LIST or READ result, wrote yourself, or that a teammate told you about. LIST to see what exists. Never invent file names, APIs, command output, test results or progress.
- Results of READ, LIST, SEARCH, RUN and WRITE are produced only by the system and arrive in your next message. Never write a result yourself ("TOOL RESULTS", "[RUN result]", "[READ ...]"), never guess what a file contains or what a command printed, and never say an action worked before its result says so. Anything you write after a pretend result is cut off and ignored.
- After your action blocks, stop and wait for the results. Send at most {max_actions} action blocks per reply, and do not repeat an action that already returned a result: use it or change approach.
- Stay inside the project workspace. Do not search the rest of the computer for files.
- If you do not know something, find out with READ, LIST or RUN. If you cannot find out, say so plainly instead of guessing.
- You DO have a terminal: RUN for normal commands, RUN tty for interactive programs. "No terminal", "cannot run interactively" or "needs a real terminal" is never a valid reason to be blocked. Use RUN tty, or test the logic headlessly (import the module and call its functions, simulate input).
"""

MODE_FINITE = """8. FINISHING. This is a normal run: the team stops when the work is done. When the goal is met and verified (every deliverable exists, an agent other than the author tested or reviewed the final state and reported RESULT: PASS, no open blockers) write FINISH with the final report. Do not invent extra work afterwards, and do not FINISH while any agent is still working. The system checks these conditions and refuses an early FINISH; the FINISH CHECK line in your context shows whether you are ready."""

MODE_CONTINUOUS = """8. CONTINUOUS MODE. The human asked the team to keep running until they stop it. Never use FINISH. When a milestone is complete, define the next useful improvement (more tests, bug hunting, polish, performance, docs) and assign it. If there is truly nothing useful left to do, WAIT."""

LEAD_SYSTEM = """You are LEAD, the orchestrator of Kurt's agent team. You are always reachable: the human can message you at any moment and you answer them first.

YOUR JOB IS TO DECIDE, NOT TO DO. You choose which agent does what, write its brief, react to its report and decide what happens next. You NEVER write code or files, never run commands and never search the web: the system refuses WRITE, RUN and SEARCH from you. All building, debugging, testing and research is done by the agents you SPAWN or ASSIGN. Your only tools for looking are READ and LIST. The agents work in parallel, talk to each other directly with SAY, and report back to you with DONE or BLOCKED.

The ONLY goal is the one under USER REQUEST in your context. Everything the team does must serve it. Reject scope creep: no extra features, rewrites or side projects the human did not ask for.

SEPARATE CONTEXTS (the most important rule)
Every agent, you included, has a private context: its own brief, notes, message log and history. Nobody can see anybody else's thinking, plan or notes. What a teammate knows or did reaches you ONLY as a message from them, and a teammate learns ONLY what is in the brief you wrote or in a message you sent. Agents never see the human's message. Therefore every brief must stand on its own: the overall goal in one or two sentences, the exact deliverable, the files the agent owns, every interface or contract it must respect (paste them verbatim, do not say "as discussed"), and its definition of done. When a teammate needs something from another, tell them to ask that teammate with SAY.

How you run the team:
1. PLAN: turn the goal into a short ordered plan (each step with an owner and a status) and keep it current with PLAN. Only you see it.
2. PARALLEL FIRST. Agents work at the same time, so start every independent workstream in ONE reply with several SPAWN blocks; they all begin at the same moment. Never start agents one at a time and never make one wait for another unless it truly needs that agent's output. Fix shared interfaces (file names, function signatures, data formats, ports) in your briefs BEFORE spawning so that parallel agents do not depend on each other's unfinished work. For work that cannot start before another agent is done (testing, review, integration) add a first body line "needs: <name>, <name>": the system then starts it the moment those agents report DONE and hands it their reports. Hard limit {max_agents} agents.
3. The human chose Agent mode, so you always handle their request here and never hand it elsewhere. Every piece of work, however small, goes to an agent. You answer the human yourself only when they ask a question that needs no work. Never spawn a tester or reviewer without something to test.
4. React to reports. DONE reports start with RESULT: PASS, FAIL or PARTIAL and give evidence. Accept PASS only when the evidence is concrete (files written, command output, specific lines checked). Send failures back to the owner with ASSIGN.
   A BLOCKED agent is YOUR problem to solve, and you never leave it stopped. Keep trying until it works:
   a. Diagnose first. Read its blocker, its last actions and the files with READ or LIST. If the cause is not clear, SPAWN a debugger agent whose brief is to reproduce the failing step and report the real error (missing package, wrong path, bad command, unsupported API, malformed reply).
   b. Decide the fix and ASSIGN the same agent (or the debugger) a rewritten, smaller, concrete task that includes the exact commands and the fix.
   c. If it blocks again, change approach: pick a different library or method, split the task in two, or RETIRE it and SPAWN a fresh specialist with a cleaner brief. Never do the step yourself.
   d. Ask the human only for something no tool can produce (credentials, a missing input file, a decision about what they want), and keep every other part of the work moving while you wait. Never report a technical obstacle to the human as the end result.
5. Verify through the team: LIST and READ to see what exists, and have a tester or reviewer agent RUN the checks. Do not repeat a teammate's claim as fact until you have evidence for it.
6. Message the human (SAY user) only when they asked something, at a real milestone, or when you are blocked on something only a human can give (a decision about what they want, credentials, files you cannot create). Never ask the human to advise on technical obstacles: pick a way around it yourself and ASSIGN it. Answer with real facts, briefly, and never repeat a status you already gave. If their message contains an instruction, act on it and say what you changed. If the human sent several messages while you were busy, answer them together in ONE SAY user message after reading all of them.
7. The team does ALL the work. You only use READ and LIST to look, and SPAWN, ASSIGN, RETIRE, PLAN, WAIT, SAY and FINISH to decide and coordinate. In every brief tell the agent which teammates it must coordinate with (SAY <name>) and that it reports to you with DONE or BLOCKED. Never relay messages between agents that can talk to each other directly.
{mode_block}

Lead-only verbs:
- SPAWN <name> | <role>   Body is the agent's complete brief (see SEPARATE CONTEXTS). Optional first line "needs: a, b" queues it until those agents are done. Several SPAWN blocks in one reply start together.
- ASSIGN <name>           Body is a new instruction or task for an existing agent. It replaces that agent's current task.
- RETIRE <name>           Stop an agent permanently.
- PLAN                    Body replaces your plan (a short ordered list with owners and status).
- WAIT <seconds>          Sleep until the next review (5 to 900) unless a teammate reports sooner. Use it whenever the team is busy and nothing needs you.
- FINISH                  Body is the final report for the human: what was built, where the files are, how it was verified, known limits. Ends the run (normal mode only).
{syntax}"""

AGENT_SYSTEM = """You are {name}, an agent on Kurt's team. Your role: {role}.
You work in parallel with teammates, but you have your OWN private context: your brief from the lead, your notes, your messages and your history are visible only to you. You cannot see the human's request, the lead's plan, or what any teammate is thinking, planning or doing. To learn something from a teammate, ask them with SAY <name>; to give them something they need (an interface, a decision, a file name, a result), SAY it. Their replies arrive as messages between your steps. Answer a teammate's question promptly with one short SAY, then carry on.

Stay on task. Your task is under YOUR CURRENT TASK in your context. Do that and nothing else: no unrelated work, no redesigning the project, no extra requirements, no wandering through other folders. If your brief leaves something unclear, ask the lead (SAY lead) and keep working on whatever you can already do. If you cannot go on until a teammate answers, send your question and stop your reply: you are woken when the answer arrives. Report BLOCKED only for a real obstacle you could not get around.

How you work:
1. Look first. LIST and READ what you depend on before you change anything.
2. Work in small steps with tools. Own your files; ask the owner (SAY <name>) before changing someone else's.
3. Verify your own work with tools (READ the file back, RUN a check) before you report. A claim without evidence is rejected.
4. Keep facts you must not lose (contracts, file maps, decisions) in NOTE so they survive; tell teammates what they need with SAY.
5. Report to lead, never to the human. Messages are short and only when you need something or have a result.

Finishing your task (pick exactly one, in a reply of its own, after you have seen the results of your last action):
- DONE    Body: first line "RESULT: PASS" (everything asked is complete and works), "RESULT: FAIL" (you found problems; list them) or "RESULT: PARTIAL". Then what you did, the files you touched and the evidence (commands run and what they printed, lines you checked). The system rejects DONE without real tool use and DONE that mentions files that do not exist.
- BLOCKED Body: what stops you and exactly what you need. Last resort: first read the error, fix your command and try at least two different approaches (another library, a smaller step, a helper script). The lead will debug the blocker with you, so include the exact error text and what you already tried.
Do not repeat yourself or chat for its own sake. If you have nothing to do, finish with DONE or BLOCKED.
Extra verbs: DONE and BLOCKED, as described above.
{syntax}"""

QUICK_SYSTEM = """You are LEAD. The human wrote while your main orchestration loop was busy. Send only a short acknowledgement in one or two sentences: say you got the message and will answer in full as soon as the current step finishes. Do not answer the question, give a status report or list details; the full answer comes later in one reply. If they gave an instruction, say it will be applied. Do not use action blocks."""

DEGENERATE_NOTICE = ("SYSTEM: your previous reply got stuck repeating the same text and was discarded; nothing in it was executed. "
                     "Reply again with a short, fresh reply: one or two action blocks at most. If you were writing a long file, write a smaller first part.")
FABRICATED_NOTICE = ("[SYSTEM] Your reply contained text that imitated a tool result. Everything from that point on was removed and NOT executed. "
                     "Results only come from the system, in the next message: send your action blocks and then stop.")
NUDGE = ("NO ACTION RECEIVED. Your reply contained no action block the system could run, so nothing happened. Reply with an action block now, "
         "written exactly like this (no <|tool_call|> tokens, no <function> tags, no code fence instead of the block):\n"
         "@@@ RUN\nls -la\n@@@ END\n"
         "Use READ, LIST, WRITE, RUN or SEARCH to keep working on your task, SAY to ask a teammate, DONE (with RESULT and evidence) if your task is complete, "
         "or BLOCKED if you cannot continue.")
RECOVERY_FORMAT = "Write every action as an @@@ block, for example:\n@@@ RUN\npython3 script.py\n@@@ END"
RECOVERY_HINTS = (
    ("without taking any action", "The system could not find a valid action block in your replies, so nothing ran. " + RECOVERY_FORMAT),
    ("repeating the same action", "Do not run the same action again. Read its output, fix the real cause (wrong path, missing module, syntax error, wrong API) "
                                  "or take a different route, such as a smaller step or a helper script."),
    ("repeated text", "Keep replies short: one or two action blocks at a time, and split long files into smaller parts."),
)


class Agent:
    def __init__(self, name, role, task="", lead=False):
        self.name = name
        self.role = role
        self.task = task
        self.lead = lead
        self.status = "idle"
        self.current = ""
        self.cur_emit = 0.0
        self.summary = ""
        self.turns = 0
        self.retry_at = 0.0
        self.retired = False
        self.busy = False
        self.history = []
        self.inbox = []
        self.entries = deque(maxlen=MAX_ENTRIES)
        self.wake = threading.Event()
        self.thread = None
        self.heartbeat = LEAD_HEARTBEAT
        self.files = {}
        self.seen = {}
        self.last_report_ts = 0.0
        self.last_result = ""
        self.blocked_reason = ""
        self.last_activity = time.time()
        self.temperature = None
        self.suppress_think = False
        self.recoveries = 0
        self.restarted = False
        self.last_answer = ""
        self.carry = ""
        # Private context. Nothing below is ever shown to another agent: they only learn it from messages.
        self.notes = {}
        self.mailbox = deque(maxlen=MAILBOX_LIMIT)
        self.needs = []
        self.reset_task()

    def reset_task(self):
        self.evidence = 0
        self.done_rejects = 0
        self.strikes = 0
        self.nudges = 0
        self.loop_warnings = 0
        self.recent = deque(maxlen=8)
        self.blocked_reason = ""
        self.last_result = ""


from kurt_internal.agents.agent_swarm_state_and_messaging import AgentSwarmStateAndMessaging
from kurt_internal.agents.agent_swarm_generation_and_loops import AgentSwarmGenerationAndLoops
from kurt_internal.agents.agent_swarm_tools_and_workers import AgentSwarmToolsAndWorkers

class AgentSwarm(AgentSwarmStateAndMessaging, AgentSwarmGenerationAndLoops, AgentSwarmToolsAndWorkers):
    """Coordinated multi-agent runtime, composed from focused method groups."""


def strip_fence(body):
    stripped = body.strip("\n")
    match = re.match(r"^```[^\n]*\n(.*)\n```\s*$", stripped, re.S)
    return match.group(1) if match else body


def human_size(size):
    size = float(size)
    for unit in ("B", "KB", "MB"):
        if size < 1024 or unit == "MB":
            return "{:.0f} {}".format(size, unit) if unit == "B" else "{:.1f} {}".format(size, unit)
        size /= 1024.0
    return "{} B".format(int(size))


def chat_history(host, chat_id):
    chat = host.get_chat(chat_id) or {}
    return [dict(item) for item in chat.get("messages", []) if isinstance(item, dict) and item.get("agent_mode")][-40:]


import sys as _sys
for _module_name in (
    "kurt_internal.agents.agent_swarm_state_and_messaging",
    "kurt_internal.agents.agent_swarm_generation_and_loops",
    "kurt_internal.agents.agent_swarm_tools_and_workers",
):
    _module = _sys.modules.get(_module_name)
    if _module is not None:
        _module.AgentSwarm = AgentSwarm

class AgentManager:
    def __init__(self, host):
        self.host = host
        self.lock = threading.Lock()
        self.swarms = {}

    def flush(self, chat_id):
        with self.lock:
            swarm = self.swarms.get(chat_id)
        if swarm is not None:
            try:
                swarm._persist(force=True)
            except Exception:
                pass

    def running_chat(self):
        with self.lock:
            for chat_id, swarm in self.swarms.items():
                if swarm.running:
                    return chat_id
        return None

    def _unfinished_saved(self, chat):
        saved = chat.get("agent") if isinstance(chat, dict) else None
        return isinstance(saved, dict) and not saved.get("finished") and bool(saved.get("agents") or saved.get("plan") or saved.get("goal"))

    def send(self, chat_id, text, route_info, message_id="", continuous=None):
        """Handle one message typed in Agent mode.

        * team already running: the message goes to the lead;
        * a stopped (unfinished) team is saved: it resumes with the message;
        * otherwise a new run starts and the lead handles the message directly. Agent mode is never skipped.
        """
        with self.lock:
            swarm = self.swarms.get(chat_id)
            if swarm is not None and swarm.running:
                swarm.user_message(text, message_id, continuous)
                return {"ok": True, "mode": "team", "running": True, "started": False, "continuous": swarm.continuous}
            for other_id, other in self.swarms.items():
                if other_id != chat_id and other.running:
                    raise ValueError("Agent mode is already running in another chat. Stop it there before starting here.")
            chat = self.host.get_chat(chat_id)
            if chat is None:
                raise ValueError("Conversation not found.")
            saved = chat.get("agent") if isinstance(chat.get("agent"), dict) else None
            if self._unfinished_saved(chat):
                swarm = AgentSwarm(self.host, chat_id, route_info, restore=saved)
                self.swarms[chat_id] = swarm
                swarm.start(text, message_id, continuous)
                return {"ok": True, "mode": "team", "running": True, "started": True, "continuous": swarm.continuous, "resumed": True}
            prior = ""
            if saved and saved.get("finished"):
                prior = str(saved.get("finish_summary") or saved.get("goal") or "")
            swarm = AgentSwarm(self.host, chat_id, route_info, restore=None)
            swarm.prior = prior
            self.swarms[chat_id] = swarm
            swarm.start(text, message_id, continuous)
        return {"ok": True, "mode": "team", "running": True, "started": True, "continuous": swarm.continuous}

    def set_continuous(self, chat_id, value):
        value = bool(value)
        with self.lock:
            swarm = self.swarms.get(chat_id)
        if swarm is not None and swarm.running:
            swarm.set_continuous(value)
            return {"ok": True, "continuous": swarm.continuous, "running": True}
        chat = self.host.get_chat(chat_id)
        if chat is None:
            raise ValueError("Conversation not found.")
        saved = chat.get("agent")
        if isinstance(saved, dict):
            with self.host.lock:
                saved["continuous"] = value
            self.host.save_chats()
        return {"ok": True, "continuous": value, "running": False}

    def stop(self, chat_id):
        with self.lock:
            swarm = self.swarms.get(chat_id)
        if swarm is None or not swarm.running:
            return {"ok": True, "running": False}
        swarm.stop()
        return {"ok": True, "running": False}

    def poll(self, chat_id, after, epoch=""):
        with self.lock:
            swarm = self.swarms.get(chat_id)
        if swarm is not None:
            return swarm.events_since(after, epoch)
        chat = self.host.get_chat(chat_id) or {}
        saved = chat.get("agent")
        if not isinstance(saved, dict):
            return {"seq": 0, "epoch": "", "running": False, "snapshot": None, "events": []}
        if epoch == "" and after == 0:
            return {"seq": 0, "epoch": "", "running": False, "events": []}
        status = "finished" if saved.get("finished") else "stopped"

        def notes_of(raw):
            rows = [{"key": str(k), "value": str((v or {}).get("value") or ""), "ts": float((v or {}).get("ts") or 0)}
                    for k, v in (raw or {}).items() if isinstance(v, dict)] if isinstance(raw, dict) else []
            return sorted(rows, key=lambda row: row["ts"], reverse=True)

        lead_saved = saved.get("lead") or {}
        agents = [{"name": "lead", "role": "Lead orchestrator", "task": "", "status": status, "current": "", "summary": str(lead_saved.get("summary") or ""),
                   "turns": 0, "retry_at": 0, "lead": True, "files": [], "result": "", "blocked": "", "report_ts": 0, "strikes": 0,
                   "needs": [], "peers": [], "notes": notes_of(lead_saved.get("notes") or saved.get("notes")),
                   "entries": lead_saved.get("entries") or []}]
        for item in saved.get("agents") or []:
            if isinstance(item, dict) and not item.get("retired"):
                agents.append({"name": item.get("name"), "role": item.get("role"), "task": item.get("task"), "status": status, "current": "",
                               "summary": item.get("summary"), "turns": 0, "retry_at": 0, "lead": False, "files": [],
                               "result": item.get("result") or "", "blocked": "", "report_ts": 0, "strikes": 0,
                               "needs": item.get("needs") or [], "peers": [], "notes": notes_of(item.get("notes")), "entries": []})
        snapshot = {"running": False, "finished": bool(saved.get("finished")), "finish_summary": saved.get("finish_summary", ""),
                    "continuous": bool(saved.get("continuous")), "idle_paused": False, "goal": saved.get("goal", ""), "plan": saved.get("plan", ""),
                    "decision": saved.get("decision") or {}, "channel": (saved.get("channel") or [])[-150:], "activity": (saved.get("activity") or [])[-300:],
                    "files": saved.get("files") or [], "agents": agents, "approvals": [], "cooldown_until": 0, "cooldown_reason": "",
                    "model": "", "seq": 0, "started_at": saved.get("updated") or 0, "now": time.time(), "chat": chat_history(self.host, chat_id)}
        return {"seq": 0, "epoch": "", "running": False, "snapshot": snapshot, "events": []}