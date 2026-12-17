"""Terminal input and footer UI implementation."""

import contextlib

class TerminalUI:
    """Fixed bottom area (live status line + rounded input box + hints) under a scrolling output region."""

    GREEN = "\x1b[38;5;78m"
    BRIGHT_GREEN = "\x1b[1;38;5;83m"
    BORDER = "\x1b[38;5;244m"
    BORDER_BUSY = "\x1b[38;5;239m"
    DIM = "\x1b[38;5;245m"
    CYAN = "\x1b[38;5;80m"
    REV = "\x1b[7m"
    NOREV = "\x1b[27m"
    RESET = "\x1b[0m"
    HINTS = "/help · /mode · /models · /link · @ files"
    HINTS_BUSY = "Esc to interrupt"
    PLACEHOLDER = "Message Kurt…"
    PLACEHOLDER_BUSY = "Working… press Esc to interrupt"
    HEIGHT = 5  # context row, input frame, and compact command hints
    PICKER_VISIBLE = 5
    tag = ""

    def __init__(self):
        self.width, self.rows = term_size()
        self.enabled = (
            sys.stdin.isatty()
            and sys.stdout.isatty()
            and self.width >= 56
            and self.rows >= 14
        )
        self.scroll_bottom = max(1, self.rows - self.HEIGHT)
        self.footer_top = self.scroll_bottom + 1
        self.keys = KeyReader()
        self.main_editor = LineEditor()
        self.editor = self.main_editor
        self.busy = False
        self.notice = ""
        self.meter = None
        self.last_display = ""
        self._ticker = None
        self._tick_stop = None
        self._last_frame = None
        self._cursor_col = 5
        self._stale = False
        self._file_cache = []
        self._file_cache_at = 0.0
        self._picker_context = None
        self._picker_query = None
        self._picker_matches = []
        self._picker_selected = 0
        self._picker_dismissed = None
        self._picker_rendered_rows = 0
        self._last_picker_frame = None

    # ---- lifecycle
    def start(self):
        if not self.enabled:
            return False
        with TERMINAL_LOCK:
            # Anchor the footer without printing placeholder blank lines into the conversation.
            sys.stdout.write("\x1b7" + f"\x1b[1;{self.scroll_bottom}r" + "\x1b8")
            sys.stdout.flush()
        return True

    def stop(self):
        if not self.enabled:
            return
        self.end_work()
        with TERMINAL_LOCK:
            sys.stdout.write("\x1b[?7h\x1b[?2004l\x1b[r")
            if self._stale:
                sys.stdout.write(f"\x1b[{self.scroll_bottom};1H\r\n")
            sys.stdout.write("\r\x1b[J\x1b[?25h")
            sys.stdout.flush()
        self.enabled = False

    @contextlib.contextmanager
    def raw(self):
        """Raw keyboard input (output processing stays on) with bracketed paste enabled."""
        fd = old = None
        if os.name != "nt":
            import termios
            fd = sys.stdin.fileno()
            old = termios.tcgetattr(fd)
            new = termios.tcgetattr(fd)
            new[0] &= ~(termios.BRKINT | termios.ICRNL | termios.INPCK
                        | termios.ISTRIP | termios.IXON)
            new[3] &= ~(termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG)
            new[6][termios.VMIN] = 1
            new[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSADRAIN, new)
            self.keys.reset()
            with TERMINAL_LOCK:
                sys.stdout.write("\x1b[?2004h")
                sys.stdout.flush()
        try:
            yield
        finally:
            if old is not None:
                import termios
                with TERMINAL_LOCK:
                    sys.stdout.write("\x1b[?2004l")
                    sys.stdout.flush()
                termios.tcsetattr(fd, termios.TCSADRAIN, old)

    # ---- layout
    def _sync_size(self):
        cols, rows = term_size()
        if (cols, rows) == (self.width, self.rows):
            return
        old_top = self.footer_top
        self.width, self.rows = cols, rows
        self.scroll_bottom = max(1, rows - self.HEIGHT)
        self.footer_top = self.scroll_bottom + 1
        out = "\x1b7" + f"\x1b[1;{self.scroll_bottom}r"
        for r in range(max(1, min(old_top, self.footer_top)), rows + 1):
            out += f"\x1b[{r};1H\x1b[2K"
        sys.stdout.write(out + "\x1b8")
        self._stale = True
        self._last_frame = None

    def _context_status(self):
        ed = self.main_editor
        text = ed.buf
        files = []
        for match in re.finditer(r"(?<!\S)@([\w./\\-]+)", text):
            candidate = safe_path(match.group(1))
            if candidate and candidate.is_file():
                rel = str(candidate.relative_to(Path.cwd())).replace("\\", "/")
                if rel not in files:
                    files.append(rel)

        picker_ctx = self._picker_context
        if picker_ctx and self._picker_matches:
            selected = self._picker_matches[min(self._picker_selected, len(self._picker_matches) - 1)]
            target = selected[0] + ("/" if selected[1] else "")
            activity = "selecting file"
        elif files:
            target = files[0]
            action = self._activity_for(text)
            selected = f"{len(files)} file{'s' if len(files) != 1 else ''} selected"
            activity = selected if action == "ready" else f"{action}  ·  {selected}"
        else:
            target = self._default_context_file() or Path.cwd().name or "project"
            activity = self._activity_for(text)

        meter = f"  ·  ctx {CONTEXT_PCT}%" if CONTEXT_PCT else ""
        lead = f"{self.tag}  ·  " if self.tag else ""
        return f"{lead}in {short_path(target, max(12, min(42, w_safe_width(self.width))))}  ·  {activity}{meter}"

    @staticmethod
    def _activity_for(text):
        value = text.lower()
        if re.search(r"\b(debug|traceback|exception|error|bug)\b", value):
            return "debugging"
        if re.search(r"\b(test|pytest|benchmark|spec)\b", value):
            return "running tests"
        if re.search(r"\b(fix|edit|modify|change|update|implement|create|write|refactor|remove|delete)\b", value):
            return "editing"
        if re.search(r"\b(find|search|locate|where|grep)\b", value):
            return "searching"
        if re.search(r"\b(explain|read|review|inspect|understand|describe|summari[sz]e)\b", value):
            return "reading"
        if re.search(r"\b(run|execute|install|deploy)\b", value):
            return "running command"
        return "ready"

    @staticmethod
    def _default_context_file():
        root = Path.cwd()
        likely = (
            "main.py", "app.py", "index.py", "manage.py", "src/main.py", "src/app.py",
            "index.html", "src/index.html", "index.js", "index.ts", "src/index.js",
            "src/main.js", "src/main.ts", "src/App.jsx", "src/App.tsx", "main.go",
            "Cargo.toml", "pyproject.toml", "package.json",
        )
        for name in likely:
            if (root / name).is_file():
                return name
        py_files = sorted(x.name for x in root.glob("*.py") if x.is_file())
        if len(py_files) == 1:
            return py_files[0]
        return None

    def _status_row(self, w):
        m = self.meter
        if m is None:
            label = self._context_status()
            return f"{self.DIM} {fit_cells(label, w - 1)}{self.RESET}" + " " * max(0, w - 1 - cell_len(label))
        t = m.elapsed
        frame = SPINNER[int(t * 8) % len(SPINNER)]
        parts = [fmt_elapsed(t)]
        if m.tokens:
            parts.append(f"↓ {fmt_tokens(m.tokens)} tokens")
        parts.append("esc to interrupt")
        head = f" {frame} {m.label}…"
        meta = " (" + " · ".join(parts) + ")"
        if cell_len(head + meta) > w:
            meta = fit_cells(meta, max(0, w - cell_len(head))).rstrip()
        pad = " " * max(0, w - cell_len(head) - cell_len(meta))
        return f"{self.BRIGHT_GREEN}{head}{self.RESET}{self.DIM}{meta}{self.RESET}{pad}"

    def _file_candidates(self, refresh=False):
        now = time.monotonic()
        if not refresh and self._file_cache and now - self._file_cache_at < 2.0:
            return self._file_cache
        root = Path.cwd()
        found = []
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS)
            rel_dir = Path(dirpath).relative_to(root)
            for name in sorted(dirs):
                path = (rel_dir / name).as_posix()
                found.append((path, True))
            for name in sorted(files):
                path = (rel_dir / name).as_posix()
                found.append((path, False))
        self._file_cache = sorted(found, key=lambda item: (item[0].lower(), not item[1]))
        self._file_cache_at = now
        return self._file_cache

    @staticmethod
    def _mention_context(editor):
        prefix = editor.buf[:editor.pos]
        match = re.search(r"(?<!\S)@([^\s]*)$", prefix)
        if not match:
            return None
        return (match.start(), editor.pos, match.group(1))

    def _matches_for_query(self, query):
        query = query.replace("\\", "/")
        if query.startswith("./"):
            query = query[2:]
        candidates = self._file_candidates()
        if "/" in query:
            parent, leaf = query.rsplit("/", 1)
            parent = parent.strip("/")
            results = [
                item for item in candidates
                if item[0].rpartition("/")[0] == parent
                and item[0].rsplit("/", 1)[-1].lower().startswith(leaf.lower())
            ]
        elif not query:
            results = candidates
        else:
            q = query.lower()
            results = [item for item in candidates if q in item[0].lower()]
            results.sort(key=lambda item: (
                0 if item[0].lower().startswith(q) else
                1 if item[0].rsplit("/", 1)[-1].lower().startswith(q) else 2,
                item[0].lower(),
            ))
        return results

    def _refresh_picker_state(self):
        context = self._mention_context(self.editor)
        if context is None:
            self._picker_context = None
            self._picker_query = None
            self._picker_matches = []
            self._picker_selected = 0
            self._picker_dismissed = None
            return
        signature = (self.editor.buf, self.editor.pos)
        if signature == self._picker_dismissed:
            self._picker_context = None
            self._picker_matches = []
            return
        query = context[2]
        if query != self._picker_query:
            self._picker_selected = 0
        self._picker_context = context
        self._picker_query = query
        self._picker_matches = self._matches_for_query(query)
        if self._picker_matches:
            self._picker_selected %= len(self._picker_matches)
        else:
            self._picker_selected = 0

    def _picker_lines(self, w):
        self._refresh_picker_state()
        if not self._picker_context or not self._picker_matches:
            return []
        matches = self._picker_matches
        selected = self._picker_selected
        visible = min(self.PICKER_VISIBLE, len(matches))
        start = max(0, min(selected - visible // 2, len(matches) - visible))
        header = f" Files  ·  {selected + 1}/{len(matches)}  ·  ↑↓ move  Enter select  Esc close"
        lines = [f"{self.DIM}{fit_cells(header, w)}{self.RESET}"]
        for i in range(start, start + visible):
            path, is_dir = matches[i]
            label = path + ("/" if is_dir else "")
            prefix = " › " if i == selected else "   "
            fitted = fit_cells(prefix + label, w)
            if i == selected:
                lines.append(f"{self.REV}{self.CYAN}{fitted}{self.RESET}")
            else:
                lines.append(f"{self.DIM}{fitted}{self.RESET}")
        return lines

    def _select_picker_item(self):
        if not self._picker_context or not self._picker_matches:
            return False
        start, end, _ = self._picker_context
        path, is_dir = self._picker_matches[self._picker_selected]
        insertion = "@" + path + ("/" if is_dir else "")
        ed = self.editor
        ed.buf = ed.buf[:start] + insertion + ed.buf[end:]
        ed.pos = start + len(insertion)
        ed.hist_idx = None
        self._picker_dismissed = None if is_dir else (ed.buf, ed.pos)
        self._picker_context = None
        self._picker_matches = []
        self._picker_query = None
        self._picker_selected = 0
        return is_dir

    def _hint_row(self, w):
        hint = " " + (self.HINTS_BUSY if self.busy else self.HINTS)
        if self.notice and cell_len(hint) + 3 + cell_len(self.notice) <= w:
            used = cell_len(hint) + 3 + cell_len(self.notice)
            return (f"{self.DIM}{hint}   {self.RESET}{self.GREEN}{self.notice}{self.RESET}"
                    + " " * (w - used))
        return f"{self.DIM}{fit_cells(hint, w)}{self.RESET}"

    def _input_row(self, inner, border):
        R = self.RESET
        avail = inner - 4  # " > " prefix plus one spare cell for the cursor
        ed = self.editor
        if not ed.buf:
            ph = self.PLACEHOLDER_BUSY if self.busy else self.PLACEHOLDER
            if self.busy:
                body = f"{self.REV} {self.NOREV}{self.DIM}{fit_cells(ph, avail - 1)}{R}"
            else:
                body = f"{self.DIM}{fit_cells(ph, avail)}{R}"
            used = avail
            self._cursor_col = 5
        else:
            visible, ci = _window(ed.display(), ed.pos, avail)
            before, after = visible[:ci], visible[ci:]

            def style(s):
                return ed.TOKEN_RE.sub(lambda m: f"{self.CYAN}{m.group(0)}{R}", s)

            self._cursor_col = 5 + cell_len(before)
            if self.busy:
                cur, rest = (after[:1] or " "), after[1:]
                body = f"{style(before)}{self.REV}{cur}{self.NOREV}{style(rest)}"
                used = cell_len(before) + cell_len(cur) + cell_len(rest)
            else:
                body = style(before + after)
                used = cell_len(visible)
        pad = " " * max(0, inner - 3 - used)
        return f"{border}│{R} {self.BRIGHT_GREEN}>{R} {body}{R}{pad}{border}│{R}"

    def _lines(self):
        w = max(20, self.width - 1)  # keep the last column free
        inner = w - 2
        border = self.BORDER_BUSY if self.busy else self.BORDER
        return [
            self._status_row(w),
            f"{border}╭{'─' * inner}╮{self.RESET}",
            self._input_row(inner, border),
            f"{border}╰{'─' * inner}╯{self.RESET}",
            self._hint_row(w),
        ]

    def draw_footer(self, preserve_cursor=True, active=False):
        if not self.enabled:
            return
        with TERMINAL_LOCK:
            self._sync_size()
            self._refresh_picker_state()
            lines = self._lines()
            popup_lines = self._picker_lines(max(20, self.width - 1)) if not self.busy else []
            footer_frame = "\x1b[?7l" + "".join(
                f"\x1b[{self.footer_top + i};1H{line}\x1b[K" for i, line in enumerate(lines)
            )
            popup_top = max(1, self.footer_top - len(popup_lines))
            popup_frame = ""
            if self._picker_rendered_rows > len(popup_lines):
                old_top = max(1, self.footer_top - self._picker_rendered_rows)
                for row in range(old_top, min(popup_top, old_top + self._picker_rendered_rows)):
                    popup_frame += f"\x1b[{row};1H\x1b[K"
            popup_frame += "".join(
                f"\x1b[{popup_top + i};1H{line}\x1b[K" for i, line in enumerate(popup_lines)
            )
            self._picker_rendered_rows = len(popup_lines)
            self._last_picker_frame = popup_frame
            frame = footer_frame + popup_frame + "\x1b[?7h"
            if preserve_cursor:
                if frame == self._last_frame:
                    return
                self._last_frame = frame
                out = "\x1b7" + frame + "\x1b8"
            else:
                self._last_frame = None
                col = max(1, min(self._cursor_col, self.width - 1))
                out = frame + f"\x1b[{self.footer_top + 2};{col}H" + ("\x1b[?25h" if active else "")
            sys.stdout.write(out)
            sys.stdout.flush()

    def redraw(self):
        self.draw_footer(preserve_cursor=True)

    # ---- state
    def set_busy(self, busy):
        if not self.enabled:
            return
        self.busy = busy
        self.editor = LineEditor() if busy else self.main_editor
        with TERMINAL_LOCK:
            sys.stdout.write("\x1b[?25l" if busy else "\x1b[?25h")
            sys.stdout.flush()
        self.draw_footer(preserve_cursor=True)

    def set_notice(self, notice):
        if not self.enabled:
            return
        self.notice = notice
        self.draw_footer(preserve_cursor=True)

    def begin_work(self, meter):
        if not self.enabled:
            return
        self.meter = meter
        self._tick_stop = threading.Event()
        self._ticker = threading.Thread(target=self._tick, args=(self._tick_stop,), daemon=True)
        self.draw_footer(preserve_cursor=True)
        self._ticker.start()

    def _tick(self, stop):
        while not stop.wait(0.12):
            try:
                self.draw_footer(preserve_cursor=True)
            except Exception:
                pass

    def end_work(self):
        if self._tick_stop is not None:
            self._tick_stop.set()
            if self._ticker is not None:
                self._ticker.join(timeout=1)
        self._tick_stop = self._ticker = None
        if self.meter is not None:
            self.meter.stop()
            self.meter = None
            self.draw_footer(preserve_cursor=True)

    # ---- input
    def _restore_content_cursor(self):
        with TERMINAL_LOCK:
            if self._stale:
                sys.stdout.write(f"\x1b[{self.scroll_bottom};1H\r\n")
                self._stale = False
            else:
                sys.stdout.write("\x1b8")
            sys.stdout.flush()

    def read_line(self):
        ed = self.main_editor
        ed.reset()
        self.editor = ed
        self.notice = ""
        self.last_display = ""
        with TERMINAL_LOCK:
            sys.stdout.write("\x1b7")  # remember where output continues
            sys.stdout.flush()
        self._stale = False
        try:
            with self.raw():
                self.draw_footer(preserve_cursor=False, active=True)
                while True:
                    ev = self.keys.read(timeout=0.4)
                    if ev is None:
                        if self._size_changed():
                            self.draw_footer(preserve_cursor=False, active=True)
                        continue
                    if ev[0] == "eof":
                        raise EOFError
                    if ev[0] == "key" and self._picker_context and self._picker_matches:
                        if ev[1] == "up":
                            self._picker_selected = (self._picker_selected - 1) % len(self._picker_matches)
                            self.draw_footer(preserve_cursor=False, active=True)
                            continue
                        if ev[1] == "down":
                            self._picker_selected = (self._picker_selected + 1) % len(self._picker_matches)
                            self.draw_footer(preserve_cursor=False, active=True)
                            continue
                        if ev[1] == "enter":
                            is_dir = self._select_picker_item()
                            self.draw_footer(preserve_cursor=False, active=True)
                            if is_dir:
                                continue
                            continue
                        if ev[1] == "escape":
                            self._picker_dismissed = (ed.buf, ed.pos)
                            self._picker_context = None
                            self._picker_matches = []
                            self._picker_selected = 0
                            self.draw_footer(preserve_cursor=False, active=True)
                            continue
                    act = ed.feed(ev)
                    if act == "submit":
                        line, self.last_display = ed.value(), ed.display()
                        ed.remember()
                        ed.reset()
                        self.draw_footer(preserve_cursor=False)
                        return line
                    if act == "interrupt":
                        if ed.buf:
                            ed.reset()
                            self.draw_footer(preserve_cursor=False, active=True)
                            continue
                        raise KeyboardInterrupt
                    if act == "eof":
                        raise EOFError
                    self.draw_footer(preserve_cursor=False, active=True)
        finally:
            self._restore_content_cursor()

    def _size_changed(self):
        return term_size() != (self.width, self.rows)
