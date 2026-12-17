"""AgentSwarm methods for executing tool actions, spawning and retiring workers and the status report."""

import kurt_agent as _agent_core
globals().update({name: value for name, value in vars(_agent_core).items() if not name.startswith("__")})

class AgentSwarmToolsAndWorkers:
    def _execute(self, agent, turn):
        results, finished, said_to_user, stop_turn = [], False, False, False
        if turn.fabricated:
            results.append(FABRICATED_NOTICE)
        seen, actions = set(), []
        for item in turn.actions:
            key = (item.verb, item.args.strip(), item.body.strip())
            if key in seen:
                continue
            seen.add(key)
            actions.append(item)
        if len(actions) > MAX_ACTIONS_PER_TURN:
            dropped = len(actions) - MAX_ACTIONS_PER_TURN
            actions = actions[:MAX_ACTIONS_PER_TURN]
            results.append("[LIMIT] Only the first {} action blocks were run; {} were dropped. Send them again in your next reply if still needed.".format(
                MAX_ACTIONS_PER_TURN, dropped))
        if agent.lead:
            allowed = []
            for item in actions:
                if item.verb in LEAD_FORBIDDEN:
                    results.append(LEAD_FORBIDDEN_NOTICE.format(verb=item.verb))
                else:
                    allowed.append(item)
            actions = allowed
        has_work = any(item.verb in TOOL_VERBS for item in actions)
        prefetched = self._prefetch_reads(agent, actions)
        for index, item in enumerate(actions):
            verb, args, body = item.verb, item.args, item.body
            if verb in LEAD_ONLY and not agent.lead:
                results.append("[{} rejected] Only lead may use {}.".format(verb, verb))
                continue
            if verb in WORKER_ONLY and agent.lead:
                continue
            self._trace("action", agent, verb=verb, args=args, body=body, closed=item.closed)
            try:
                if verb == "SAY":
                    target, _sep, inline = args.partition(" ")
                    text = body.strip() or inline.strip()
                    message, reason = self._post(agent.name, target or "all", text, checked=True)
                    if message is None:
                        if reason and reason != "empty":
                            results.append("[SAY suppressed] " + reason)
                    elif target.lower() in ("user", "human") and agent.lead:
                        said_to_user = True
                elif verb == "NOTE":
                    key = slug(args or "note", "note")
                    value = body.strip() or args
                    with self.lock:
                        existing = agent.notes.get(key)
                        unchanged = bool(existing) and existing["value"] == value
                        if not unchanged and not existing and len(agent.notes) >= NOTES_LIMIT:
                            results.append("[NOTE rejected] Your notes are full. Reuse an existing key to overwrite it.")
                            continue
                        if not unchanged:
                            agent.notes[key] = {"value": value, "ts": time.time()}
                    if not unchanged:
                        self._emit("note", agent=agent.name, key=key, note={"value": clip(value, 3000), "ts": agent.notes[key]["ts"]})
                        self._activity(agent, "note", "Private note: {}".format(key), detail=value)
                elif verb == "DONE":
                    outcome = self._accept_done(agent, body.strip() or args.strip(), has_work)
                    if outcome:
                        self._trace("action_result", agent, verb=verb, result=outcome)
                        results.append(outcome)
                    else:
                        finished = True
                elif verb == "BLOCKED":
                    self._block(agent, clip(body.strip() or args.strip(), 1200) or "No reason given.")
                    finished = True
                elif verb == "FINISH":
                    outcome = self._try_finish(agent, args, body)
                    if outcome:
                        self._trace("action_result", agent, verb=verb, result=outcome)
                        results.append(outcome)
                        stop_turn = True
                    else:
                        finished = True
                        stop_turn = True
                elif verb == "SPAWN":
                    results.append(self._logged(agent, verb, args, self._spawn(agent, args, body)))
                elif verb == "ASSIGN":
                    results.append(self._logged(agent, verb, args, self._assign(agent, args, body)))
                elif verb == "RETIRE":
                    results.append(self._logged(agent, verb, args, self._retire(agent, args)))
                elif verb == "PLAN":
                    plan = clip(body.strip(), 6000)
                    if plan != self.plan:
                        with self.lock:
                            self.plan = plan
                        self._emit("plan", plan=self.plan)
                        self._activity(agent, "plan", "Updated the plan", detail=plan)
                elif verb == "WAIT":
                    try:
                        agent.heartbeat = max(5, min(900, int(float(args.split()[0]))))
                    except (ValueError, IndexError):
                        agent.heartbeat = LEAD_HEARTBEAT
                    if self._blocked_workers():
                        agent.heartbeat = min(agent.heartbeat, LEAD_HEARTBEAT)
                    self._set_current(agent, "Waiting for the team", force=True)
                elif verb in TOOL_VERBS:
                    if not item.closed and verb == "WRITE":
                        results.append("[WRITE rejected] Your reply was cut off before '@@@ END', so the file was NOT written (a half-written file would be corrupt). "
                                       "Write a smaller file, or split the content into several files, and finish each block with @@@ END.")
                        self._trace("action_result", agent, verb=verb, args=args, result=results[-1])
                        continue
                    self._note_work(agent)
                    started = time.monotonic()
                    if index in prefetched:
                        failure, outcome = prefetched[index]
                        if failure:
                            raise outcome
                    else:
                        outcome = self._tool(agent, verb, args, body)
                    self._trace("action_result", agent, verb=verb, args=args, seconds=round(time.monotonic() - started, 3), result=outcome)
                    results.append(self._track_repeat(agent, item, outcome))
            except StopRequested:
                raise
            except Exception as exc:
                self._trace("action_error", agent, verb=verb, args=args, body=body, error=exc)
                results.append("[{} failed] {}".format(verb, clip(exc, 800)) + self._missing_hint(verb))
            if self.finished or agent.restarted or (agent.status == "blocked" and not agent.lead):
                break
        results = [item for item in results if item]
        if agent.restarted or (agent.status == "blocked" and not finished and not agent.lead and agent.blocked_reason):
            finished = True
        return results, finished, said_to_user, stop_turn

    def _prefetch_reads(self, agent, actions):
        """Run the read-only actions (READ, LIST, SEARCH) that open a reply at the same time instead of one by one.

        They cannot affect each other, so a reply with five READs costs the time of the slowest one. The scan stops
        at the first WRITE or RUN: anything after a change must see that change, so it runs in order as usual.
        Returns {action index: (failed, outcome or exception)}.
        """
        batch = []
        for index, item in enumerate(actions):
            if item.verb in MUTATING_VERBS:
                break
            if item.verb in READ_ONLY_VERBS:
                batch.append(index)
        if len(batch) < 2:
            return {}
        done = {}

        def run(index):
            item = actions[index]
            try:
                return index, (False, self._tool(agent, item.verb, item.args, item.body))
            except StopRequested as exc:
                return index, (True, exc)
            except Exception as exc:
                return index, (True, exc)

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(batch), 6), thread_name_prefix="kurt-read") as pool:
            for index, outcome in pool.map(run, batch):
                done[index] = outcome
        return done

    def _logged(self, agent, verb, args, outcome):
        self._trace("action_result", agent, verb=verb, args=args, result=outcome)
        return outcome

    def _missing_hint(self, verb):
        if verb in ("READ", "LIST"):
            return "\nFiles that exist in the workspace:\n" + self.workspace_files_text(25)
        return ""

    def _track_repeat(self, agent, item, result):
        """Flag an agent that keeps repeating the same action with the same result."""
        key = (item.verb, _oneline(item.args)[:200], hashlib.md5(item.body.encode("utf-8", "replace")).hexdigest()[:8])
        digest = hashlib.md5(str(result).encode("utf-8", "replace")).hexdigest()[:8]
        agent.recent.append((key, digest))
        repeats = sum(1 for entry in agent.recent if entry == (key, digest))
        if repeats < MAX_REPEAT_ACTIONS:
            return result
        agent.loop_warnings += 1
        agent.recent.clear()
        if agent.lead:
            return result + "\n[LOOP WARNING] You already did this exact action {} times with the same result. Use what you have or change approach.".format(repeats)
        if agent.loop_warnings >= MAX_LOOP_WARNINGS:
            self._block(agent, "I got stuck repeating the same action ({} {}) with the same result, so I stopped instead of looping. "
                               "I need a different approach or more information.".format(item.verb, clip(_oneline(item.args) or _oneline(item.body), 80)), auto=True)
            return result
        return result + "\n[LOOP WARNING] You already did this exact action {} times with the same result. Use the result, change your approach, or report BLOCKED.".format(repeats)

    def _accept_done(self, agent, text, has_work):
        text = clip(text, 1500) or "Task complete."
        if has_work:
            return "[DONE ignored] Do not combine DONE with other actions. Wait for their results, check them, then send DONE alone."
        problems = []
        if agent.evidence == 0:
            problems.append("you have not read, written, run or searched anything for this task, so there is no evidence. Do the work with tools first")
        missing = self.missing_claimed_files(text)
        if missing:
            problems.append("your summary mentions files that do not exist in the workspace: {}. Check WORKSPACE FILES, then correct the summary or create them".format(", ".join(missing[:6])))
        if problems and agent.done_rejects < MAX_DONE_REJECTS:
            agent.done_rejects += 1
            return "[DONE rejected] " + "; ".join(problems) + "."
        if problems:
            text += "\n(UNVERIFIED: {})".format("; ".join(problems))
        result = RESULT_RE.search(text)
        agent.last_result = result.group(1).upper() if result else ("PARTIAL" if problems else "")
        agent.summary = text
        agent.last_report_ts = time.time()
        agent.blocked_reason = ""
        agent.recoveries = 0
        self._note_work(agent)
        self._set_status(agent, "done", current="Finished: waiting for the lead")
        self._activity(agent, "done", "Reported done" + (" ({})".format(agent.last_result) if agent.last_result else ""), detail=text, ok=not problems and agent.last_result != "FAIL")
        self.post(agent.name, "lead", "[DONE] " + text)
        self._deliver_to_user(clip(text, 1200), sender=agent.name)
        self._release_queued()
        return ""

    def _blocked_workers(self):
        with self.lock:
            return [a for a in self.agents.values() if not a.lead and a.status == "blocked"]

    @staticmethod
    def _recovery_hint(reason):
        lowered = str(reason or "").lower()
        for needle, hint in RECOVERY_HINTS:
            if needle in lowered:
                return hint
        return "Read the last results carefully, fix the cause, and try a different approach instead of repeating what failed."

    def _blocker_brief(self, agent, reason):
        """What the lead needs to debug a blocker: the reason, the agent's latest actions and its last raw reply."""
        lines = [reason.strip() or "No reason given.", "", "Restarts so far: {} of {} automatic.".format(agent.recoveries, MAX_AUTO_RECOVERIES)]
        with self.lock:
            recent = [item for item in list(self.activity)[-80:] if item.get("agent") == agent.name][-6:]
        if recent:
            lines.append("Its latest actions:")
            for item in recent:
                lines.append("- {}{}: {}".format(item.get("kind"), " (failed)" if item.get("ok") is False else "", clip(item.get("text"), 160)))
        if agent.last_answer.strip():
            lines.append("Its last raw reply:\n" + clip(agent.last_answer.strip(), 600))
        return "\n".join(lines)

    def _auto_recover(self, agent, reason):
        """Restart a stuck subagent on the same task with a clean history and a concrete fix, without bothering anyone."""
        agent.recoveries += 1
        number = agent.recoveries
        task = agent.task
        note = ("RECOVERY {}/{}: your previous attempt stopped automatically ({}). {}\n"
                "Continue the task from where you were; check WORKSPACE FILES and do not redo what already worked.\nYOUR TASK: {}").format(
            number, MAX_AUTO_RECOVERIES, clip(reason, 240), self._recovery_hint(reason), clip(task, 1500))
        agent.reset_task()
        agent.history = []
        agent.inbox = []
        agent.temperature = RETRY_TEMPERATURE
        agent.restarted = True
        self._note_work(agent)
        self._activity(agent, "recover", "{} hit a problem and was restarted automatically ({}/{})".format(agent.name, number, MAX_AUTO_RECOVERIES),
                       detail=note, ok=None)
        self._set_status(agent, "working", current="Recovering (attempt {} of {})".format(number, MAX_AUTO_RECOVERIES))
        agent.inbox.append({"from": "system", "text": note, "ts": time.time()})
        agent.wake.set()

    def _block(self, agent, reason, auto=False):
        if auto and not agent.lead and agent.recoveries < MAX_AUTO_RECOVERIES:
            self._auto_recover(agent, reason)
            return
        agent.blocked_reason = reason
        agent.summary = "BLOCKED: " + reason
        agent.last_report_ts = time.time()
        agent.last_result = ""
        self._note_work(agent)
        self._set_status(agent, "blocked", current="Blocked: " + clip(reason, 100))
        self._activity(agent, "blocked", "{} is blocked: the lead is working on a fix".format(agent.name) + (" (after automatic restarts)" if auto else ""),
                       detail=reason, ok=False)
        self.post(agent.name, "lead", "[BLOCKED] " + self._blocker_brief(agent, reason))
        self.lead.heartbeat = min(self.lead.heartbeat, BLOCK_HEARTBEAT)
        self.idle_paused = False
        self.idle_reviews = 0

    def _spawn(self, agent, args, body):
        name_part, _sep, role_part = args.partition("|")
        name = slug(name_part, "agent")
        role = clip(role_part.strip() or "Specialist", 120)
        if name.lower() in RESERVED_NAMES:
            return "[SPAWN rejected] '{}' is a reserved name. Pick another.".format(name)
        needs, brief = split_needs(body)
        mission = clip(brief or role, TASK_LIMIT)
        existing = self._find(name)
        if existing is not None:
            return self._assign(agent, name, mission)
        with self.lock:
            live = [item for item in self.agents.values() if not item.lead and item.status != "retired"]
            if len(live) >= MAX_SUBAGENTS:
                return "[SPAWN rejected] The team already has {} agents. RETIRE one first.".format(MAX_SUBAGENTS)
            member = Agent(name, role, mission)
            member.needs = [need for need in needs if need.lower() != name.lower() and need.lower() in self.agents
                            and self.agents[need.lower()].status != "retired"]
            unknown = [need for need in needs if need not in member.needs]
            member.status = "queued" if member.needs else "working"
            member.current = ("Waiting for " + ", ".join(member.needs)) if member.needs else "Starting"
            self.agents[name.lower()] = member
        self._emit("agent", agent=self._agent_view(member, entries=0))
        self._activity(agent, "spawn", "Added {} ({}){}".format(name, role, " after " + ", ".join(member.needs) if member.needs else ""), detail=mission)
        note = " Ignored unknown 'needs': {}.".format(", ".join(unknown)) if unknown else ""
        if member.needs:
            self._release_queued()
            return "[SPAWN ok] {} ({}) is queued and starts when {} is done.{}".format(name, role, ", ".join(member.needs), note)
        self._launch(member)
        self.post("lead", name, mission, kind="assignment")
        return "[SPAWN ok] {} ({}) is running now, in parallel with the others.{}".format(name, role, note)

    def _assign(self, agent, args, body):
        name = args.strip().split()[0] if args.strip() else ""
        target = self._find(name)
        if target is None or target.lead:
            return "[ASSIGN rejected] No active agent named '{}'.".format(name)
        text = body.strip()
        if not text:
            return "[ASSIGN rejected] The instruction is empty."
        if target.status == "queued":
            target.task = clip(text, TASK_LIMIT)
            self._emit("agent", agent=self._agent_view(target, entries=0))
            return "[ASSIGN ok] {} has not started yet; its brief was replaced and it still starts when its dependencies are done.".format(target.name)
        if target.status == "blocked":
            target.history = []  # a blocked agent's history holds the very mistakes that stopped it: start it clean
            target.temperature = RETRY_TEMPERATURE
        target.reset_task()
        self._set_status(target, "working", task=clip(text, TASK_LIMIT), current="Starting")
        self._activity(agent, "assign", "Gave {} a task".format(target.name), detail=text)
        self.post("lead", target.name, text, kind="assignment")
        return "[ASSIGN ok] {} received the task.".format(target.name)

    def _retire(self, agent, args):
        name = args.strip().split()[0] if args.strip() else ""
        target = self._find(name)
        if target is None or target.lead:
            return "[RETIRE rejected] No active agent named '{}'.".format(name)
        target.retired = True
        target.wake.set()
        self._set_status(target, "retired", current="")
        self._activity(agent, "retire", "Retired {}".format(target.name))
        self._release_queued()
        return "[RETIRE ok] {} stopped.".format(target.name)

    def _approval(self, agent, kind, title, detail="", command="", path=""):
        host = self.host
        if host.settings.get("always_allow"):
            return True
        approval_id = uuid.uuid4().hex
        gate = threading.Event()
        pending = {"event": gate, "approved": None, "chat_id": self.chat_id, "created": time.time()}
        payload = {"id": approval_id, "kind": kind, "title": title, "detail": detail, "command": command, "path": path,
                   "agent": agent.name}
        with host.lock:
            host.pending_approvals[approval_id] = pending
        with self.lock:
            self.pending[approval_id] = payload
        previous = agent.status
        self._set_status(agent, "waiting", current="Waiting for your approval")
        self._emit("approval", approval=payload)
        deadline = time.time() + APPROVAL_TIMEOUT
        while pending["approved"] is None and time.time() < deadline and not self.stop_event.is_set():
            gate.wait(1.0)
        approved = pending["approved"] is True
        with host.lock:
            host.pending_approvals.pop(approval_id, None)
        with self.lock:
            self.pending.pop(approval_id, None)
        self._emit("approval_resolved", id=approval_id, approved=approved)
        if not self.stop_event.is_set() and agent.status == "waiting":
            self._set_status(agent, previous if previous != "waiting" else "working", current="")
        return approved

    @staticmethod
    def _sha(data):
        return hashlib.sha256(data if isinstance(data, bytes) else str(data).encode("utf-8")).hexdigest()

    def _mark_change(self, agent):
        self.last_change_ts = time.time()
        self.last_writer = agent.name

    def _tool(self, agent, verb, args, body):
        host = self.host
        argument = (args or body or "").strip()
        if verb == "READ":
            self._set_current(agent, "Reading " + clip(argument, 60), force=True)
            path = host.resolve_user_read_path(self.chat_id, argument)
            if not self._within_scope(path):
                return ("[READ rejected] {} is outside the project workspace ({}). Stay inside the workspace. "
                        "If you need something from elsewhere, ask lead.").format(path, self._workspace_label())
            if path.is_dir():
                self._activity(agent, "list", "Listed " + (self._rel(path) or "."), ok=True)
                return self._list_dir(path, "READ")
            if path.stat().st_size > 2_000_000:
                return "[READ failed] {} is larger than 2 MB.".format(path)
            raw = path.read_bytes()
            if b"\x00" in raw[:4096]:
                return "[READ failed] {} looks binary.".format(path)
            agent.seen[str(path)] = self._sha(raw)
            agent.evidence += 1
            self._activity(agent, "read", "Read {}".format(self._rel(path)), ok=True)
            return "[READ {}]\n{}".format(path, clip(raw.decode("utf-8", errors="replace"), READ_LIMIT))
        if verb == "LIST":
            self._set_current(agent, "Listing " + clip(argument or ".", 60), force=True)
            path = host.chat_work_root(self.chat_id) if not argument or argument == "." else host.resolve_user_read_path(self.chat_id, argument)
            if not self._within_scope(path):
                return ("[LIST rejected] {} is outside the project workspace ({}). Stay inside the workspace.").format(path, self._workspace_label())
            self._activity(agent, "list", "Listed " + (self._rel(path) or "."), ok=True)
            return self._list_dir(path, "LIST")
        if verb == "SEARCH":
            self._set_current(agent, "Searching: " + clip(argument, 60), force=True)
            result = host.search_web(argument)
            if not result.get("ok"):
                self._activity(agent, "search", "Search failed: " + clip(argument, 80), detail=str(result.get("message", "")), ok=False)
                return "[SEARCH failed] {}".format(result.get("message", "unknown error"))
            agent.evidence += 1
            lines = ["[SEARCH results for: {}]".format(argument)]
            for number, item in enumerate(result.get("results", []), 1):
                lines.append("{}. {}\nURL: {}\nSnippet: {}".format(number, item.get("title", "Untitled"), item.get("url", ""), item.get("snippet", "")))
            self._activity(agent, "search", "Searched: " + clip(argument, 80), ok=True)
            return clip("\n\n".join(lines), RESULT_LIMIT)
        if verb == "WRITE":
            target = args.strip().strip("\"'")
            if not target:
                return "[WRITE rejected] No path was given."
            content = strip_fence(body)
            if not content.endswith("\n"):
                content += "\n"
            resolved = host.resolve_working_path(self.chat_id, target, allow_missing=True)
            rel = self._rel(resolved)
            new_sha = self._sha(content)
            current_sha = self._sha(resolved.read_bytes()) if resolved.is_file() else None
            if current_sha is not None and current_sha != new_sha and agent.seen.get(str(resolved)) != current_sha:
                owner = self.file_state.get(rel, {}).get("by")
                return ("[WRITE held] {} already exists{} and you have not read its current version. "
                        "READ it first, then send the WRITE again, so you do not overwrite work you have not seen.").format(
                            rel, " (last changed by {})".format(owner) if owner and owner != agent.name else "")
            self._set_current(agent, "Writing " + rel, force=True)
            if not self._approval(agent, "write_file", "{} wants to write a file".format(agent.name),
                                  detail="{}\n\n{}".format(resolved, clip(content, 4000)), path=str(resolved)):
                self._trace("declined", agent, verb="WRITE", path=rel)
                self._activity(agent, "write", "Write declined: " + rel, ok=False)
                return "[WRITE declined] The user declined this change. Nothing was written: {}".format(target)
            chat = host.get_chat(self.chat_id) or {}
            with self.file_lock:
                resolved = host.resolve_working_path(self.chat_id, target, allow_missing=True)
                current = hashlib.sha256(resolved.read_bytes()).hexdigest() if resolved.is_file() else None
                outcome = host.apply_approved_file(self.chat_id, target, content, current, str(chat.get("linked_folder") or ""))
            size = len(content.encode("utf-8"))
            info = {"by": agent.name, "ts": time.time(), "sha": new_sha, "size": size, "rel": rel}
            with self.lock:
                self.file_state[rel] = info
                agent.files[rel] = size
            agent.seen[str(resolved)] = new_sha
            agent.evidence += 1
            if current != new_sha:
                self._mark_change(agent)
            self._emit("file", file={"path": rel, "by": agent.name, "ts": info["ts"], "size": size})
            self._activity(agent, "write", "Wrote {} ({})".format(rel, human_size(size)), detail=clip(content, 1800), ok=True)
            return "[WRITE succeeded] {}".format(outcome.get("message") or resolved)
        if verb == "RUN":
            # '@@@ RUN python3 -c "' followed by a body: the first line is part of the command, never discard it.
            command = "\n".join(part for part in (args.strip(), body.strip()) if part)
            tty = None
            first_word = args.strip().split(None, 1)
            if first_word and first_word[0].lower() == "tty":
                inline = first_word[1].strip() if len(first_word) > 1 else ""
                command_lines, key_lines = [], []
                for line in (body.strip() or inline).splitlines():
                    if line.strip().upper().startswith("KEYS:"):
                        key_lines.append(line.split(":", 1)[1])
                    else:
                        command_lines.append(line)
                command = "\n".join(command_lines).strip()
                tty = {"keys": parse_tty_keys(" ".join(key_lines)), "timeout": TTY_TIMEOUT}
            if not command:
                return "[RUN rejected] No command was given."
            self._set_current(agent, "Running: " + _short(command.split("\n")[0], 150), force=True)
            readonly = False
            try:
                readonly = bool(host.is_readonly_command(self.chat_id, command))
            except Exception:
                readonly = False
            if not readonly and not self._approval(agent, "command", "{} wants to run a command".format(agent.name),
                                                   detail="Runs with your account's permissions in the project workspace.", command=command):
                self._trace("declined", agent, verb="RUN", command=command)
                self._activity(agent, "run", "Command declined", detail=command, ok=False)
                return "[RUN declined] The user declined this command. It was not executed: {}".format(command)
            try:
                host.prewarm_chat_environment(self.chat_id, with_pip=host._command_needs_pip(command))
            except Exception:
                pass
            before = self._signature()
            try:
                before_outputs = host._snapshot_outputs(host.chat_work_root(self.chat_id))
            except Exception:
                before_outputs = {}
            terminal_id = uuid.uuid4().hex[:12]
            terminal = {"id": terminal_id, "command": command, "output": "$ " + command + "\n",
                        "ts": time.time(), "live": True}
            with self.lock:
                self.terminals.append(terminal)
                self.terminals = self.terminals[-8:]
            self._emit("terminal", action="start", id=terminal_id, command=command, ts=terminal["ts"])

            def stream_terminal(chunk, reset=False):
                text_chunk = str(chunk or "")
                with self.lock:
                    for item in reversed(self.terminals):
                        if item.get("id") == terminal_id:
                            item["output"] = text_chunk if reset else str(item.get("output") or "") + text_chunk
                            item["output"] = item["output"][-24000:]
                            break
                self._emit("terminal", action="chunk", id=terminal_id, text=text_chunk, reset=bool(reset))

            try:
                if tty is not None:
                    outcome = host.run_command(self.chat_id, command, tty=tty, on_output=stream_terminal)
                else:
                    outcome = host.run_command(self.chat_id, command, on_output=stream_terminal)
            except TypeError as exc:
                if "on_output" not in str(exc):
                    raise
                outcome = host.run_command(self.chat_id, command, **({"tty": tty} if tty is not None else {}))
                if outcome.get("output"):
                    stream_terminal(outcome.get("output"))
            extracting = is_extract_command(command)
            if not extracting and self._signature() != before:
                self._mark_change(agent)
            agent.evidence += 1
            ok = bool(outcome.get("ok"))
            exit_code = outcome.get("returncode", -1)
            elapsed = outcome.get("elapsed")
            with self.lock:
                for item in reversed(self.terminals):
                    if item.get("id") == terminal_id:
                        item.update({"live": False, "ok": ok, "returncode": exit_code, "elapsed": elapsed})
                        item["output"] = (str(item.get("output") or "") + "\n[Exit {} · {}s]".format(exit_code, elapsed if elapsed is not None else "?"))[-24000:]
                        break
            self._emit("terminal", action="done", id=terminal_id, returncode=exit_code,
                       ok=ok, elapsed=elapsed)
            try:
                for generated in ([] if extracting else host.collect_user_outputs(self.chat_id, before_outputs)):
                    row = {"by": agent.name, "ts": time.time(), "size": generated.get("size", 0),
                           "rel": generated.get("path", ""), "output": True, "mime": generated.get("mime", ""),
                           "area": generated.get("area", "work")}
                    with self.lock:
                        self.file_state[generated["path"]] = row
                    self._emit("file", file={"path": generated["path"], **row})
            except Exception:
                pass
            self._trace("command", agent, command=command, readonly=readonly, tty=tty, ok=ok, returncode=outcome.get("returncode", -1),
                        output=outcome.get("output") or "")
            text = "[RUN result]\nCommand: {}\nExit code: {}\nStatus: {}\nOutput:\n{}".format(
                command, outcome.get("returncode", -1), "succeeded" if ok else "failed",
                clip(outcome.get("output") or "(no output)", RESULT_LIMIT))
            if agent.lead:
                agent.last_report_ts = time.time()
                agent.last_result = "PASS" if ok else "FAIL"
            self._activity(agent, "run", "{} `{}`".format("Ran" if ok else "Command failed:", _short(command.split("\n")[0], 150)),
                           detail="exit code {}\n{}".format(outcome.get("returncode", -1), clip(outcome.get("output") or "(no output)", 2000)), ok=ok)
            return text
        return ""

    def _list_dir(self, path, label):
        try:
            rel = self._rel(path)
        except Exception:
            rel = str(path)
        parent = "./" if rel in ("", ".") else "./" + str(rel).lstrip("/")
        try:
            entries = sorted(path.iterdir(), key=lambda entry: (not entry.is_dir(), entry.name.casefold()))
        except OSError as exc:
            return "[{} failed] {}".format(label, exc)
        rows = []
        for item in entries[:80]:
            try:
                shown = "./" + item.name
                if item.is_symlink():
                    rows.append("{} (symlink)".format(shown))
                elif item.is_dir():
                    rows.append("{}/".format(shown))
                else:
                    rows.append("{} ({} bytes)".format(shown, item.stat().st_size))
            except OSError:
                continue
        if len(entries) > len(rows):
            rows.append("… {} more entries not shown".format(len(entries) - len(rows)))
        text = "[{}]\nParent: {}\n{}".format(label, parent, "\n".join(rows) or "(empty)")
        if not rows:
            text += ("\nThis folder is empty: nothing has been created here yet. Do NOT search other folders or invent files. "
                     "If your task depends on a teammate's output, report BLOCKED and say who you are waiting for; otherwise create what your task needs.")
        return text

    def _status_report(self):
        with self.lock:
            members = [item for item in self.agents.values() if not item.lead and item.status != "retired"]
            plan = self.plan.strip()
            recent = [item for item in self.channel if item.get("from") not in ("user", "system")][-3:]
        lines = []
        if self.finished:
            lines.append("The project is finished.")
        if members:
            lines.append("Team status:")
            for member in members:
                report = clip(member.summary, 220).replace("\n", " ") or "no report yet"
                lines.append("- {} ({}): {}. Last report: {}".format(member.name, clip(member.role, 60), member.status, report))
        else:
            lines.append("No subagents are running yet.")
        if plan:
            lines.append("Plan:\n" + clip(plan, 700))
        if recent:
            lines.append("Latest updates:")
            for item in recent:
                lines.append("- {}: {}".format(item.get("from"), clip(item.get("text"), 200).replace("\n", " ")))
        return "\n".join(lines)

    def _quick_reply(self, message):
        lead = self.lead
        try:
            state = "{}\n\nTHE HUMAN ASKED: {}".format(self.private_context(lead), message["text"])
            messages = [{"role": "system", "content": QUICK_SYSTEM}, {"role": "user", "content": state}]
            _reasoning, answer = self._generate(lead, messages, max_tokens=QUICK_REPLY_TOKENS, entries=False)
            prose, _actions = parse_actions(answer)
            answer = prose.strip()
            if not answer:
                answer = "Got it. I will finish the current step and reply in full."
            if answer:
                message["quick_reply"] = answer
                self.post("lead", "user", answer, kind="quick")
        except StopRequested:
            return
        except Exception as exc:
            self._trace("quick_reply_error", lead, error=exc)
            self._note_entry(lead, "error", "Quick reply failed: {}".format(clip(exc, 300)))
