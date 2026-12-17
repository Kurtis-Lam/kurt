"""Per-message CLI conversation execution."""

class ChatTurn:
    """One user message handled exactly like the browser's chat endpoint, with terminal prompts
    standing in for the Approve / Decline cards."""

    MAX_ROUNDS = 4

    def __init__(self, session, user_text, model_text=None):
        self.s = session
        self.app = session.app
        self.W = session.web
        self.user_text = user_text
        self.model_text = model_text or user_text
        self.worklog = []
        self.artifacts = {}
        self.messages = []
        self.model = ""
        self.route_candidates = []
        self.active = 0
        self.failed = set()
        self.original_keys = []
        self.gen_seconds = 0.0
        self.gen_calls = 0
        self.usage_calls = 0
        self.usage_tokens = 0
        self.output_chars = 0
        self.thinking_seconds = 0.0
        self.rationale_chunks = []
        self.last_reasoning = ""
        self.last_meter = None
        self.mode = session.mode
        self.effort = "thinking" if self.mode == "normal" else "expert"
        self.use_thinking = think_enabled()

    # ------------------------------------------------------------ helpers
    def log(self, text, ok=None, detail=None):
        self.worklog.append({"text": str(text), "ok": ok, "detail": str(detail or "")[:12000]})
        if len(self.worklog) > 120:
            del self.worklog[:-120]
        mark = {True: "[green]✔[/]", False: "[red]✖[/]"}.get(ok, "[dim]•[/]")
        console.print(f"  {mark} [dim]{escape(str(text))}[/]")

    def apply_candidate(self, candidate):
        self.model = candidate["model"]
        keys = candidate.get("provider_keys")
        PROVIDER_KEYS[:] = self.original_keys
        self.app.set_model(self.model)
        if keys is not None:
            PROVIDER_KEYS[:] = list(keys)
        elif candidate.get("key_id"):
            chosen = next((k for k in self.original_keys if str(k.get("id")) == str(candidate["key_id"])), None)
            if chosen is None:
                raise ValueError("The selected API key is no longer available.")
            PROVIDER_KEYS[:] = [chosen]

    def ask(self, question):
        try:
            return Prompt.ask(question, choices=["y", "n"], default="n", console=console) == "y"
        except (KeyboardInterrupt, EOFError):
            console.print()
            return False

    def approval(self, kind, title, detail="", command="", path=""):
        payload = {"id": uuid.uuid4().hex, "kind": kind, "title": title, "detail": detail,
                   "command": command, "path": path, "artifactPath": path}
        item = {"kind": "approval", "text": title, "ok": None,
                "detail": detail or command or path or "No action will occur until you approve.",
                "approval": payload, "approved": None}
        self.worklog.append(item)
        approved = self.ask(f"{title} — approve?")
        item["approved"] = approved
        item["ok"] = approved
        return approved, item

    # --------------------------------------------------------- generation
    def stream_once(self, call_messages, think):
        meter = Meter()
        self.last_meter = meter
        ui = TERMINAL_UI if TERMINAL_UI and TERMINAL_UI.enabled else None
        console.print()
        if ui:
            ui.set_busy(True)
            ui.begin_work(meter)
        else:
            console.print(Text("✦ K is thinking…", style="bold bright_green"))
        printer = StreamPrinter()
        afilter = ActionFilter()
        answer, rationale = [], []
        state = {"in_think": False, "pend": "", "thinking": False, "answer": False, "ended": None}
        started = time.monotonic()
        exact_tokens = None
        stream = None

        def push_reasoning(text):
            if not text:
                return
            rationale.append(text)
            meter.label = "Thinking"
            if not state["thinking"]:
                printer.flush()
                console.print(Text("Thinking", style="bold green"))
                state["thinking"] = True
            printer.write(text, "dim green")

        def push_answer(text):
            if not text:
                return
            meter.label = "Preparing action" if afilter.in_block else "Writing"
            if not state["answer"]:
                printer.flush()
                if state["thinking"]:
                    console.print()
                console.print(Text("K › ", style="bold bright_green"), end="")
                state["answer"] = True
            answer.append(text)
            visible = afilter.feed(text)
            if visible:
                printer.write(visible)
            if state["ended"] is None and rationale and text.strip():
                state["ended"] = time.monotonic()

        def route_text(text, final=False):
            state["pend"] += text
            while True:
                tag = self.W.THINK_TAG_RE.search(state["pend"])
                if tag:
                    before = state["pend"][:tag.start()]
                    closing = bool(tag.group(1))
                    if closing and not state["in_think"]:
                        earlier = "".join(answer) + before
                        answer.clear()
                        push_reasoning(earlier)
                    elif state["in_think"]:
                        push_reasoning(before)
                    else:
                        push_answer(before)
                    state["in_think"] = not closing
                    state["pend"] = state["pend"][tag.end():]
                    continue
                hold = ""
                if not final:
                    cut = state["pend"].rfind("<")
                    if cut != -1 and ">" not in state["pend"][cut:] and len(state["pend"]) - cut < 12:
                        hold = state["pend"][cut:]
                        state["pend"] = state["pend"][:cut]
                (push_reasoning if state["in_think"] else push_answer)(state["pend"])
                state["pend"] = hold
                break

        self.gen_calls += 1
        try:
            with BusyListener():
                stream = stream_chat(
                    call_messages, model=self.model, think=think,
                    temperature={"thinking": 0.2, "expert": 0.15}[self.effort],
                    max_tokens={"thinking": 8192, "expert": 16384}[self.effort],
                    reasoning_effort={"thinking": "medium", "expert": "high"}[self.effort],
                )
                for kind, chunk in stream:
                    if not chunk:
                        continue
                    name = str(kind or "").strip().lower().replace("-", "_")
                    if name in self.W.MODEL_RATIONALE_KINDS or name in self.W.THINKING_KINDS:
                        if isinstance(chunk, str):
                            meter.tokens += 1
                            push_reasoning(chunk)
                        continue
                    if name in ("usage", "stats", "metadata") and isinstance(chunk, dict):
                        usage = chunk.get("usage") if isinstance(chunk.get("usage"), dict) else chunk
                        value = next((usage.get(k) for k in (
                            "completion_tokens", "output_tokens", "completionTokens",
                            "outputTokens", "eval_count") if usage.get(k) is not None), None)
                        try:
                            if value is not None:
                                exact_tokens = max(int(value), exact_tokens or 0)
                                meter.tokens = exact_tokens
                        except (TypeError, ValueError):
                            pass
                        meter.gen_secs = (usage.get("eval_duration") or 0) / 1e9
                        meter.wait_secs = ((usage.get("load_duration") or 0)
                                           + (usage.get("prompt_eval_duration") or 0)) / 1e9
                        continue
                    if name == "content":
                        meter.tokens += 1
                        route_text(chunk if isinstance(chunk, str) else str(chunk))
                route_text("", final=True)
        except KeyboardInterrupt:
            printer.flush()
            console.print("\n[yellow]⏹ interrupted[/]")
            raise TurnAborted()
        except Exception:
            printer.flush()
            raise
        finally:
            printer.flush()
            meter.stop()
            if stream is not None and callable(getattr(stream, "close", None)):
                try:
                    stream.close()
                except Exception:
                    pass
            self.gen_seconds += max(0.0, time.monotonic() - started)
            if ui:
                ui.end_work()
                ui.set_busy(False)
        raw = "".join(answer).strip()
        if not raw:
            raise RuntimeError("The model returned no response text.")
        console.print()
        print_summary(meter)
        if exact_tokens is not None:
            self.usage_calls += 1
            self.usage_tokens += exact_tokens
        self.output_chars += sum(len(c) for c in answer)
        self.last_reasoning = "".join(rationale).strip()
        if rationale:
            self.thinking_seconds += max(0.0, (state["ended"] or time.monotonic()) - started)
            self.rationale_chunks.extend(rationale)
        return raw

    def generate(self):
        available = [i for i in range(len(self.route_candidates)) if i not in self.failed]
        if self.active in available:
            available.remove(self.active)
            available.insert(0, self.active)
        queue = list(available)
        empty_retries = {}
        last_error = None
        while queue:
            index = queue.pop(0)
            candidate = self.route_candidates[index]
            retry_empty = empty_retries.get(index, 0) > 0
            try:
                self.apply_candidate(candidate)
                call_messages = self.messages
                if retry_empty:
                    call_messages = list(self.messages) + [{
                        "role": "system",
                        "content": "Your previous reply was empty. Reply now with visible text or one complete action block (@@@ RUN ... @@@ END). Do not answer with reasoning only.",
                    }]
                raw = self.stream_once(call_messages, False if retry_empty else self.use_thinking)
                self.active = index
                return raw
            except (TurnAborted, KeyboardInterrupt):
                raise
            except Exception as exc:
                last_error = exc
                if str(exc) == "The model returned no response text." and empty_retries.get(index, 0) < 2:
                    empty_retries[index] = empty_retries.get(index, 0) + 1
                    queue.insert(0, index)
                    self.log("The model returned an empty reply. Retrying…", None)
                    continue
                self.failed.add(index)
                remaining = [i for i in range(len(self.route_candidates)) if i not in self.failed]
                if not remaining:
                    raise RuntimeError("Every model/key entry in this route failed. Last error: " + str(exc)) from exc
                nxt = self.route_candidates[remaining[0]]
                self.log("This model or key did not complete the request. Switching to the next entry…", False,
                         "Failed entry: {}\nReason: {}\nNext entry: {}".format(
                             candidate.get("member_label") or candidate.get("model"), str(exc)[:1200],
                             nxt.get("member_label") or nxt.get("model")))
                queue = [i for i in remaining]
        raise RuntimeError("No working model/key entry was found." + (f" {last_error}" if last_error else ""))

    def stats(self):
        seconds = max(self.gen_seconds, 0.0)
        exact = self.gen_calls > 0 and self.usage_calls == self.gen_calls
        tokens = self.usage_tokens if exact else (max(1, round(self.output_chars / 4)) if self.output_chars else 0)
        rate = tokens / seconds if seconds > 0 and tokens > 0 else 0.0
        return {"thought_seconds": round(seconds, 1), "output_tokens": int(tokens),
                "tokens_per_second": round(rate, 1), "tokens_estimated": not exact}

    # ------------------------------------------------------------ actions
    @staticmethod
    def search_text(query, result):
        if not result.get("ok"):
            return "Web search for {!r} did not complete: {}".format(query, result.get("message", "unknown error"))
        lines = ["Web search results for: " + query]
        for number, item in enumerate(result.get("results", []), 1):
            lines.append("{}. {}\nURL: {}\nSnippet: {}".format(
                number, item.get("title", "Untitled"), item.get("url", ""), item.get("snippet", "")))
        return "\n\n".join(lines)

    def do_command(self, command):
        chat = self.s.chat
        try:
            self.app.prewarm_chat_environment(self.s.chat_id, with_pip=self.app._command_needs_pip(command))
        except Exception:
            pass
        console.print(Panel(
            Syntax(command, "bash", theme="ansi_dark", word_wrap=True, background_color="default"),
            title="[bold]Run command[/]", border_style="red",
            subtitle="sandboxed · needs your OK", subtitle_align="right",
        ))
        detail = "This exact command runs in the session's isolated workspace" + (
            " / linked folder" if chat.get("linked_folder") else "") + "."
        approved, item = self.approval("command", "Run terminal command", detail=detail, command=command)
        if not approved:
            return "[Command declined] The user declined this command. It was not executed: " + command
        try:
            result = self.app.run_command(self.s.chat_id, command)
        except Exception as exc:
            result = {"ok": False, "returncode": -1, "output": str(exc), "elapsed": None}
        code = result.get("returncode", -1)
        ok = bool(result.get("ok"))
        output = str(result.get("output") or "(No terminal output.)")
        elapsed = result.get("elapsed")
        item["output"] = {"text": output, "returncode": code, "ok": ok, "elapsed": elapsed}
        shown = output[:3000] + ("\n… (output truncated)" if len(output) > 3000 else "")
        console.print(Panel(Text(shown), title="[bold]Output[/]", subtitle=f"exit {code}",
                            subtitle_align="right", border_style="dim" if ok else "red"))
        return ("[Actual terminal result]\nCommand: {}\nExit code: {}\nStatus: {}\nDuration: {}\nOutput:\n{}\n"
                "Use this actual result; do not claim success when the exit code is non-zero.").format(
            command, code, "succeeded" if ok else "failed",
            (str(elapsed) + "s") if elapsed is not None else "not reported", output)

    def do_write(self, action, target, body):
        proposal = "@@@ {} {}\n{}\n@@@ END".format(action, target, body)
        proposed, errors = self.app.artifacts_from_answer(proposal, self.s.chat_id)
        if errors or not proposed:
            message = "; ".join(errors) if errors else "No valid file proposal was produced."
            self.log("File proposal rejected: " + target, False, message)
            return "[File proposal rejected] {}: {}".format(target, message)
        artifact = proposed[0]
        if not (artifact.get("validation") or {}).get("ok", False):
            return "[File proposal rejected] {}: validation failed.".format(target)
        self.artifacts[artifact["path"]] = artifact
        path = Path(artifact["target_path"])
        old = None
        if artifact.get("exists"):
            try:
                old, _ = read_file(path)
            except OSError:
                old = None
        display = str(path)
        if old is None:
            console.print(new_file_panel(display, artifact["content"]))
        else:
            console.print(diff_panel(old, artifact["content"], display, "Change"))
        verb = "Create " if not artifact.get("exists") else "Replace "
        approved, _ = self.approval("file", "Save file change", path=str(path), detail=verb + str(path))
        if not approved:
            artifact["validation"]["message"] = "Declined · not saved"
            return "[File write declined] The file was not saved: " + str(path)
        try:
            saved = self.app.apply_approved_file(
                self.s.chat_id, artifact["target_path"], artifact["content"],
                artifact.get("expected_sha256"), artifact.get("linked_root", ""))
        except Exception as exc:
            artifact["validation"] = {"ok": False, "checked": True, "message": "Write failed: " + str(exc)}
            self.log("Approved file write failed: " + str(path), False, str(exc))
            return "[File write failed] {}: {}".format(target, exc)
        self.s.undo.append((path, old))
        artifact["workspace_written"] = True
        artifact["approval_required"] = False
        artifact["validation"]["message"] = "Saved with approval"
        self.log("Saved approved file: " + str(path), True, saved.get("message", ""))
        return "[File write succeeded] {}".format(saved.get("path"))

    def do_read(self, argument):
        if not argument:
            return "[Read rejected] A file path is required."
        try:
            path = self.app.resolve_user_read_path(self.s.chat_id, argument)
            content = self.app.read_agent_file(str(path))
        except Exception as exc:
            self.log("Local file read failed: " + argument, False, str(exc))
            return "[Local file read failed]\nPath: {}\nReason: {}".format(argument, exc)
        cap = file_cap() if not get_remote_model(self.model) else 120000
        note = ""
        if len(content) > cap:
            note = "\n[Truncated: showing the first {:,} of {:,} characters.]".format(cap, len(content))
            content = content[:cap]
        self.log("Read local file: " + str(path), True, "Read-only access; no file was changed.")
        return "[Local file read]\nPath: {}\n\n{}{}".format(path, content, note)

    def do_list(self, argument):
        try:
            path = self.app.resolve_user_read_path(self.s.chat_id, argument or ".")
            path, entries = self.app.list_agent_directory(str(path))
        except Exception as exc:
            self.log("Directory listing failed: " + (argument or "."), False, str(exc))
            return "[Local directory listing failed]\nPath: {}\nReason: {}".format(argument, exc)
        lines = ["[Local directory listing]\nPath: " + str(path)]
        for item in entries:
            label = "[DIR] " if item["directory"] else "[LINK] " if item.get("symlink") else "[FILE] "
            lines.append(label + item["name"] + (" ({})".format(fmt_bytes(item["size"])) if item["size"] else ""))
        self.log("Listed local directory: " + str(path), True, "Read-only listing; links are not followed.")
        return "\n".join(lines)

    def do_search(self, query):
        self.log("Searching the web: " + query, None)
        result = self.app.search_web(query)
        details = self.search_text(query, result)
        self.log(result.get("message", "Web search completed."), result.get("ok"), details[:10000])
        return "[Web search result]\n" + details

    def do_subagents(self, actions):
        if self.mode != "agent":
            return "[Subagents unavailable] Subagents can only be used in Agent mode. Continue without delegating."
        actions = actions[:3]
        records = [{"name": name, "task": task} for _pos, name, task in actions]
        self.log("Lead agent delegated {} task(s) to subagents.".format(len(records)), None,
                 "Each child has its own private context: it sees only its task brief, not this chat. It cannot read files, run commands or write.")

        def run_child(task):
            # A child works in its own private context: it never sees the lead's chat history.
            # Everything it needs must be inside the task brief the lead wrote.
            system = ("You are a read-only analysis subagent with your own private context. You cannot see the "
                      "lead's conversation, only the task brief below. Do not access files, request tools, run "
                      "commands, or propose mutations. If the brief lacks something you need, say so instead of "
                      "guessing. Return concise findings and uncertainties to the lead agent.")
            history = [{"role": "system", "content": system},
                       {"role": "user", "content": "Task brief from the lead:\n" + task}]
            parts = []
            for kind, chunk in stream_chat(history, model=self.model, think=False, temperature=0.2,
                                           max_tokens=3072, reasoning_effort="medium"):
                if kind == "content" and isinstance(chunk, str):
                    parts.append(chunk)
            return "".join(parts).strip()[:12000] or "No findings returned."

        findings = []
        with console.status(f"[bold]🤖 {len(records)} subagent(s) working…[/]"):
            with concurrent_futures.ThreadPoolExecutor(max_workers=len(records), thread_name_prefix="kurt-sub") as pool:
                futures = {pool.submit(run_child, rec["task"]): (i, rec) for i, rec in enumerate(records)}
                for future in concurrent_futures.as_completed(futures):
                    i, rec = futures[future]
                    try:
                        text, ok = future.result(), True
                    except Exception as exc:
                        text, ok = "Subagent failed: " + str(exc), False
                    findings.append((i, rec["name"], text))
                    self.log("Subagent {} {}.".format(rec["name"], "completed" if ok else "failed"), ok, text)
        findings.sort()
        return "[Subagent findings for the lead agent]\n" + "\n\n".join(
            "### {}\n{}".format(name, text) for _i, name, text in findings)

    def collect_actions(self, raw):
        W = self.W
        found = []
        simple = (("RUN", W.RUN_ACTION_RE), ("SEARCH", W.SEARCH_ACTION_RE), ("READ", W.READ_ACTION_RE),
                  ("LIST", W.LIST_ACTION_RE), ("AGENT_RUN", W.AGENT_RUN_ACTION_RE),
                  ("AGENT_READ", W.AGENT_READ_ACTION_RE), ("AGENT_LIST", W.AGENT_LIST_ACTION_RE))
        for name, regex in simple:
            for match in regex.finditer(raw):
                found.append((match.start(), name, W.action_argument(match)))
        for match in W.SUBAGENT_ACTION_RE.finditer(raw):
            found.append((match.start(), "SUBAGENT", (match.group(1).strip(), match.group(2).strip())))
        for match in BLOCK_RE.finditer(raw):
            if match.group(1) in ("WRITE", "EDIT"):
                found.append((match.start(), match.group(1), (match.group(2).strip(), match.group(3))))
        for match in W.AGENT_WRITE_ACTION_RE.finditer(raw):
            found.append((match.start(), "AGENT_WRITE", (match.group(1).strip(), match.group(2))))
        found.sort(key=lambda item: item[0])
        return found

    def run_actions(self, actions):
        results = []
        subs = [(pos, arg[0].strip()[:48] or "Subagent", arg[1].strip()) for pos, act, arg in actions if act == "SUBAGENT"]
        if subs:
            results.append(self.do_subagents(subs))
        for _pos, action, argument in actions:
            if action == "SUBAGENT":
                continue
            if action in ("RUN", "AGENT_RUN"):
                results.append(self.do_command(argument) if argument
                               else "[Command rejected] The command action did not include a command.")
            elif action in ("WRITE", "EDIT", "AGENT_WRITE"):
                results.append(self.do_write(action, argument[0], argument[1]))
            elif action in ("READ", "AGENT_READ"):
                results.append(self.do_read(argument))
            elif action in ("LIST", "AGENT_LIST"):
                results.append(self.do_list(argument))
            else:
                results.append(self.do_search(argument))
        return results

    # --------------------------------------------------------------- main
    def prepare(self):
        s, app, W = self.s, self.app, self.W
        chat = s.chat
        chat_id = s.chat_id
        route_info = app.resolve_chat_route(s.route, MODEL)
        self.route_info = route_info
        previous = [
            item for item in chat.get("messages", [])[-W.MAX_MESSAGES_PER_CHAT:]
            if item.get("role") in ("user", "assistant")
            and not str(item.get("content") or "").startswith(W.EMPTY_REPLY_PLACEHOLDER_PREFIX)
            and str(item.get("content") or "").strip()
        ]
        app.store_chat_input(chat_id, self.user_text, len(chat.get("messages", [])) + 1)
        context = app.context_contents(chat_id)
        images, image_note = app.context_image_parts(chat_id)
        self.messages = [
            {"role": "system", "content": app.chat_system_prompt(chat_id, mode=self.mode, effort=self.effort)},
            {"role": "system", "content": context + "\n" + image_note + "\nUploaded files are copied into this chat's private workspace. Separately, READ/LIST may inspect local paths that the current OS account can access; uploads do not alter the originals."},
        ]
        notes = project_notes()
        if notes:
            self.messages[0]["content"] += "\nProject notes from KURT.md (the user wrote these; follow them):\n" + notes + "\n"
        self.messages.extend({"role": m["role"], "content": m["content"]} for m in previous)
        payload = ([{"type": "text", "text": self.model_text}] + images) if images else self.model_text
        self.messages.append({"role": "user", "content": payload})
        record = {"role": "user", "content": self.user_text, "message_id": uuid.uuid4().hex}
        attachments = [item["path"] for item in app.context_file_list(chat_id)]
        if attachments:
            record["attachments"] = attachments
        chat["messages"].append(record)
        chat["updated"] = time.time()
        chat["model"] = route_info["model"]
        chat["route"] = route_info["route"]
        chat["effort"] = self.effort
        chat["mode"] = self.mode
        s.save()
        self.route_candidates = route_info.get("candidates") or [route_info]
        self.model = route_info["model"]

    def run(self):
        app, W, s = self.app, self.W, self.s
        try:
            self.prepare()
        except Exception as exc:
            console.print(f"[red]{escape(str(exc))}[/] [dim]Use /models or /route to pick a model.[/]")
            return
        app.model_lock.acquire()
        self.original_keys = list(PROVIDER_KEYS)
        try:
            self.apply_candidate(self.route_candidates[0])
            final_raw, validation_errors = "", []
            for round_index in range(self.MAX_ROUNDS):
                trim_history(self.messages, self.model)
                set_context_percent(0 if get_remote_model(self.model) else context_percent(self.messages))
                if round_index == 0 and W.DESKTOP_VISUAL_REQUEST_RE.search(self.user_text):
                    final_raw = ("I can't capture or view your live desktop, screen, or GUI. Attach a screenshot to show me "
                                 "what is on screen. Both modes can read files the current OS account may access; file "
                                 "changes and commands still require your approval.")
                    console.print(Text("K › ", style="bold bright_green"), end="")
                    console.print(final_raw)
                    break
                if round_index == 0 and self.mode == "normal" and W.NORMAL_MODE_LOCAL_ACCESS_RE.search(self.user_text):
                    self.log("Local access is available in Normal mode too.", True,
                             "Reads and listings use your OS account's permissions; changes and commands need approval.")
                raw = self.generate()
                raw = W.ALT_ACTION_OPENER_RE.sub("\n@@@ ", raw)
                rationale_blocks, _reply = W.split_thinking(raw)
                round_rationale = "\n\n".join(p for p in (self.last_reasoning, rationale_blocks.strip()) if p).strip()
                if round_rationale:
                    self.worklog.append({"kind": "thinking", "text": "Thinking", "ok": None, "detail": round_rationale[:12000]})
                if rationale_blocks.strip():
                    console.print(Panel(Text(rationale_blocks.strip()[:RATIONALE_PANEL_LIMIT], style="dim"),
                                        title="Rationale", border_style="dim", expand=False))
                actions = self.collect_actions(raw)
                if actions:
                    if round_index >= self.MAX_ROUNDS - 1:
                        validation_errors.append("Kurt reached the maximum of {} tool rounds.".format(self.MAX_ROUNDS))
                    else:
                        results = self.run_actions(actions)
                        self.messages.append({"role": "assistant", "content": raw})
                        failed_search = any("did not complete" in str(item) for item in results)
                        self.messages.append({"role": "user", "content": "\n\n".join(results)
                            + "\n\nUse these actual results. Continue the task; do not repeat completed actions."
                            + ("\nWeb search failed. Do not retry it more than once more. If it keeps failing, answer in plain text from your own knowledge and say clearly that it could not be verified online."
                               if failed_search else "")})
                        continue
                edit_marker = re.search(W.ACTION_MARKER_RE + r"\s*(?:WRITE|EDIT|SYSTEM_PROMPT|AGENT_WRITE)\b", raw, re.I)
                if not actions and not edit_marker:
                    _r, probe = W.split_thinking(raw)
                    probe = BLOCK_RE.sub("", W.strip_unsupported_actions(probe)).strip()
                    if not re.search(r"\w", probe) and round_index < self.MAX_ROUNDS - 1:
                        self.log("The model produced no visible answer. Asking it to answer in plain text.", False)
                        self.messages.append({"role": "assistant", "content": raw})
                        self.messages.append({"role": "user", "content": "Your previous reply had no visible answer: it contained only reasoning, an unsupported tool call, or an incomplete action block. Answer the user's last question directly in plain text now. If you need current information, use exactly one complete block: @@@ SEARCH, the query on the next line, then @@@ END. Do not use any other tool-call format."})
                        continue
                if edit_marker:
                    preamble = raw[:edit_marker.start()]
                    has_summary = re.search(r"(?i)change\s+summary|planned\s+changes|changes\s+to\s+make", preamble)
                    if not has_summary and round_index < self.MAX_ROUNDS - 1:
                        self.log("Requesting the required file-by-file change summary before accepting edits.", False)
                        self.messages.append({"role": "assistant", "content": raw})
                        self.messages.append({"role": "user", "content": "Your response contains WRITE/EDIT actions but no clear file-by-file Change summary before them. Provide a detailed Change summary describing exactly what each file will change and why, then reproduce the complete action blocks. Do not omit or shorten file contents."})
                        continue
                    if not has_summary:
                        validation_errors.append("File changes were withheld because Kurt did not provide the required change summary.")
                        final_raw = "Kurt proposed file changes but did not provide the required file-by-file Change summary. No files from that response were accepted."
                        break
                new_artifacts, validation_errors = app.artifacts_from_answer(raw, s.chat_id)
                for artifact in [a for a in new_artifacts if a.get("kind") == "system_prompt"]:
                    self.propose_system_prompt(artifact)
                if validation_errors and round_index < self.MAX_ROUNDS - 1:
                    details = "\n".join("- " + item for item in validation_errors)
                    self.log("A generated file did not pass validation. Asking Kurt to repair it.", False, details)
                    self.messages.append({"role": "assistant", "content": raw})
                    self.messages.append({"role": "user", "content": "The application rejected these file changes during syntax/structure validation:\n" + details + "\nFix the reported problems, provide a concise Change summary, and return complete corrected file actions. Do not claim checks passed unless they do."})
                    continue
                final_raw = raw
                break
            self.finish(final_raw, validation_errors)
        except TurnAborted:
            console.print("[dim]Turn stopped. Your message is saved; ask again or rephrase.[/]")
        except KeyboardInterrupt:
            console.print("\n[yellow]⏹ interrupted[/]")
        except Exception as exc:
            console.print(f"\n[red]Error talking to the model:[/] {escape(str(exc))}")
        finally:
            PROVIDER_KEYS[:] = self.original_keys
            app.model_lock.release()

    def propose_system_prompt(self, artifact):
        content = str(artifact.get("content") or "").strip()
        if not content:
            return
        console.print(Panel(Text(_redact_keys(content)[:6000]), title="Proposed Kurt system prompt", border_style="yellow"))
        if self.ask("Apply this prompt to Kurt?"):
            self.app.settings["system_prompt"] = content
            self.app.save_settings()
            self.log("Applied the proposed system prompt.", True)
        else:
            self.log("Declined the proposed system prompt.", True)

    def finish(self, final_raw, validation_errors):
        W, app, s = self.W, self.app, self.s
        chat = s.chat
        stats = self.stats()
        _unused, reply = W.split_thinking(final_raw)
        reply = re.sub(r"\n{3,}", "\n\n", W.strip_unsupported_actions(reply)).strip()
        if validation_errors:
            reply = (reply + "\n\n**Validation warning:** " + "; ".join(validation_errors)).strip()
            console.print(f"[yellow]Validation warning:[/] {escape('; '.join(validation_errors))}")
        visible = BLOCK_RE.sub("", reply).strip()
        visible, code_artifacts = W.extract_long_code_artifacts(visible)
        for artifact in code_artifacts:
            stem, suffix = os.path.splitext(artifact["path"])
            candidate, number = artifact["path"], 2
            taken = {str(n).casefold() for n in self.artifacts}
            while candidate.casefold() in taken:
                candidate = "{}-{}{}".format(stem or "code-block", number, suffix)
                number += 1
            artifact["path"] = candidate
            self.artifacts[candidate] = artifact
        artifacts = list(self.artifacts.values())
        if visible and chat.get("title") in (None, "New conversation"):
            chat["title"] = app.generate_chat_title(self.user_text, visible, self.model)
        if (not visible or not re.search(r"\w", visible)) and not artifacts:
            visible = W.EMPTY_REPLY_PLACEHOLDER_PREFIX + " or validated file artifact. Check the work log for tool and validation results."
        rationale = "\n\n".join(str(i.get("detail") or "") for i in self.worklog
                                if isinstance(i, dict) and i.get("kind") == "thinking").strip()
        chat["messages"].append({
            "role": "assistant", "content": visible, "artifacts": artifacts,
            "worklog": self.worklog, "reasoning": rationale,
            "thinking_seconds": round(self.thinking_seconds, 1),
            "effort": self.effort, "mode": self.mode, "route": self.route_info["route"],
            "model": self.model, "stats": stats,
        })
        chat["updated"] = time.time()
        chat["model"] = self.model
        chat["effort"] = self.effort
        chat["mode"] = self.mode
        s.save()

