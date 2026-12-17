"""AgentSwarm methods for model generation, prompts and the lead and worker loops."""

import kurt_agent as _agent_core
globals().update({name: value for name, value in vars(_agent_core).items() if not name.startswith("__")})

class AgentSwarmGenerationAndLoops:
    def _on_failure(self, agent, exc, entry=None):
        detail = clip(str(exc), 600)
        reason = "rate limit" if RATE_LIMIT_RE.search(detail) else "error"
        with self.lock:
            wait = RETRY_SECONDS if reason == "rate limit" else RETRY_STEPS[min(self.failure_streak, len(RETRY_STEPS) - 1)]
            self.failure_streak += 1
        self._trace("model_failure", agent, reason=reason, retry_in_seconds=wait, error=exc)
        with self.lock:
            fresh = self.cooldown_until < time.time() + 2
            self.cooldown_until = max(self.cooldown_until, time.time() + wait)
            self.cooldown_reason = reason
            agent.retry_at = self.cooldown_until
        self._note_entry(agent, "error", "The model request hit a {}: {}\nRetrying in {} seconds.".format(reason, detail, wait))
        if fresh:
            self._activity(agent, "alert", "The model request hit a {}. All agents wait {} seconds, then retry.".format(reason, wait), detail=detail, ok=False)
        self._set_status(agent, "retrying", current="Model {}: retrying soon".format(reason))
        self._emit("state", running=True, cooldown_until=self.cooldown_until, cooldown_reason=reason)

    def _generate(self, agent, messages, max_tokens=GENERATION_TOKENS, entries=True, think=True, temperature=None):
        """Return a Generation (reasoning, answer). Retries forever with a growing pause after each failure."""
        while True:
            if self.stop_event.is_set():
                raise StopRequested()
            self._wait_cooldown(agent)
            try:
                result = self._generate_once(agent, messages, max_tokens, entries, think, temperature)
                self.failure_streak = 0
                return result
            except StopRequested:
                raise
            except Exception as exc:
                self._on_failure(agent, exc)

    def _generate_once(self, agent, messages, max_tokens, entries, think=True, temperature=None):
        host = self.host
        count = len(self.candidates)
        order = [(self.active_candidate + step) % count for step in range(count)]
        last_error = None
        for position, candidate_index in enumerate(order):
            candidate = self.candidates[candidate_index]
            empty_retry = False
            while True:
                reasoning_entry = output_entry = None
                reasoning_parts, answer_parts = [], []
                guards = {"reasoning": LoopGuard(), "answer": LoopGuard()}
                degenerate = ""
                last_view = 0.0
                started = time.monotonic()
                in_chars = sum(len(str(item.get("content") or "")) for item in messages if isinstance(item, dict))
                splitter = ThinkSplitter()
                stream = None
                entered = False
                try:
                    host.agent_gate.enter(self.stop_event.is_set)
                    entered = True
                    if agent.status != "working" and not agent.lead:
                        self._set_status(agent, "working")
                    if entries:
                        self._set_current(agent, "Thinking…", force=True)
                    call_messages = list(messages)
                    if empty_retry:
                        call_messages.append({"role": "system", "content": "Your previous reply was empty. Reply now with visible text or action blocks."})
                    last_content = call_messages[-1].get("content") if call_messages and isinstance(call_messages[-1], dict) else ""
                    self._trace("model_request", agent, model=candidate.get("model"), entry=candidate.get("member_label"),
                                position=position, empty_retry=empty_retry, think=think and not empty_retry,
                                temperature=temperature if temperature is not None else DEFAULT_TEMPERATURE, max_tokens=max_tokens,
                                messages=[{"role": item.get("role"), "chars": len(str(item.get("content") or ""))}
                                          for item in call_messages if isinstance(item, dict)],
                                last_message=str(last_content or ""))
                    stream = host.agent_stream(candidate, call_messages, max_tokens=max_tokens, think=think and not empty_retry,
                                               temperature=temperature if temperature is not None else DEFAULT_TEMPERATURE)
                    for kind, chunk in stream:
                        if self.stop_event.is_set():
                            raise StopRequested()
                        if not chunk or not isinstance(chunk, str):
                            continue
                        if kind == "reasoning":
                            pieces = [("reasoning", chunk)]
                        elif kind == "content":
                            pieces = splitter.feed(chunk)
                        else:
                            continue
                        for piece_kind, piece in pieces:
                            part = "reasoning" if piece_kind == "reasoning" else "answer"
                            (reasoning_parts if part == "reasoning" else answer_parts).append(piece)
                            guard = guards[part]
                            if guard.feed(piece) or (part == "reasoning" and guard.total > REASONING_CHAR_LIMIT):
                                degenerate = part
                                break
                            if not entries:
                                continue
                            if part == "reasoning":
                                if reasoning_entry is None:
                                    reasoning_entry = self._entry_open(agent, "thinking")
                                reasoning_entry["text"] = reasoning_entry["text"] + piece
                                self._entry_emit(agent, reasoning_entry)
                            else:
                                now = time.monotonic()
                                if now - last_view >= 0.3:
                                    last_view = now
                                    output_entry = self._view_output(agent, output_entry, "".join(answer_parts))
                        if degenerate:
                            break
                    if not degenerate:
                        for piece_kind, piece in splitter.feed("", final=True):
                            (reasoning_parts if piece_kind == "reasoning" else answer_parts).append(piece)
                    reasoning_text, answer_text = "".join(reasoning_parts), "".join(answer_parts)
                    if degenerate:
                        guard = guards[degenerate]
                        if degenerate == "reasoning":
                            reasoning_text = reasoning_text[:guard.start] if guard.start is not None else reasoning_text
                            answer_text = ""
                        else:
                            answer_text = answer_text[:guard.start] if guard.start is not None else answer_text
                        if reasoning_entry is not None:
                            self._entry_set(agent, reasoning_entry, reasoning_text + ("\n… [stopped: the model was looping]" if degenerate == "reasoning" else ""))
                        if output_entry is not None:
                            self._entry_set(agent, output_entry, display_text(answer_text) or "(discarded: the reply was stuck repeating itself)")
                        self._trace("model_degenerate", agent, model=candidate.get("model"), part=degenerate,
                                    seconds=round(time.monotonic() - started, 3), reasoning=reasoning_text, answer=answer_text)
                        self.active_candidate = candidate_index
                        return Generation(reasoning_text.strip(), answer_text.strip(), degenerate)
                    reasoning, answer = split_stray_think(reasoning_text, answer_text)
                    if not answer.strip() and not reasoning.strip():
                        raise RuntimeError("The model returned no response text.")
                    if reasoning_entry is not None:
                        self._entry_set(agent, reasoning_entry, reasoning)
                    if entries:
                        output_entry = self._view_output(agent, output_entry, answer, final=True)
                    self.active_candidate = candidate_index
                    try:
                        host.record_usage(self.chat_id, candidate.get("model"), self.route_info.get("route"),
                                          round(in_chars / 4), round((len(reasoning) + len(answer)) / 4), True,
                                          time.monotonic() - started)
                    except Exception:
                        pass
                    self._trace("model_response", agent, model=candidate.get("model"), entry=candidate.get("member_label"),
                                seconds=round(time.monotonic() - started, 3), reasoning=reasoning, answer=answer)
                    if agent.lead:
                        self._note_lead_generation(round((len(reasoning) + len(answer)) / 4), time.monotonic() - started)
                    if agent.lead and entries:
                        self._trace_lead_thinking(reasoning, time.monotonic() - started, answer)
                    return Generation(reasoning, answer)
                except StopRequested:
                    raise
                except Exception as exc:
                    last_error = exc
                    self._trace("model_error", agent, model=candidate.get("model"), entry=candidate.get("member_label"),
                                seconds=round(time.monotonic() - started, 3), partial_reasoning="".join(reasoning_parts),
                                partial_answer="".join(answer_parts), error=exc)
                    for entry in (reasoning_entry, output_entry):
                        if entry is not None:
                            self._entry_emit(agent, entry, done=True)
                    if str(exc) == "The model returned no response text." and not empty_retry:
                        empty_retry = True
                        continue
                    break
                finally:
                    close = getattr(stream, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            pass
                    if entered:
                        host.agent_gate.exit()
            if position < count - 1:
                self._note_entry(agent, "error", "This model or key failed ({}). Switching to the next entry in the group.".format(clip(last_error, 300)))
        raise last_error or RuntimeError("No working model entry was found.")

    def _view_output(self, agent, entry, raw, final=False):
        """Show only the commentary of a streaming reply and say what the agent is doing right now."""
        prose = display_text(raw)
        if prose:
            if entry is None:
                entry = self._entry_open(agent, "output")
            entry["text"] = prose
            if final:
                self._entry_emit(agent, entry, force=True, done=True)
            else:
                self._entry_emit(agent, entry)
        elif entry is not None and final:
            self._entry_emit(agent, entry, force=True, done=True)
        if not final:
            self._set_current(agent, live_activity(raw) or "Thinking…")
        return entry

    def _notes_text(self, agent, budget=6000):
        with self.lock:
            rows = sorted(agent.notes.items(), key=lambda pair: pair[1]["ts"], reverse=True)
        lines = []
        for key, item in rows:
            line = "- {}: {}".format(key, clip(item["value"], 1500))
            if budget - len(line) < 0:
                break
            budget -= len(line)
            lines.append(line)
        return "\n".join(lines) or "(none yet)"

    def _mailbox_text(self, agent, limit=CONTEXT_MESSAGES):
        with self.lock:
            rows = list(agent.mailbox)[-limit:]
        lines = []
        for item in rows:
            clock = time.strftime("%H:%M:%S", time.localtime(item["ts"])) if item.get("ts") else "--:--:--"
            flat = clip(item["text"], 400).replace("\n", " ")
            if item["dir"] == "out":
                lines.append("[{}] you -> {}: {}".format(clock, item["peer"], flat))
            else:
                lines.append("[{}] {} -> you: {}".format(clock, item["peer"], flat))
        return "\n".join(lines) or "(no messages yet)"

    def _known_files_text(self, agent, limit=30):
        """Files this agent itself wrote or read. The project folder is shared, so others may have added more: LIST shows them."""
        names = list(dict.fromkeys(list(agent.files) + [self._rel(path) for path in agent.seen]))
        if not names:
            return "(none yet. Use LIST to see what exists in the project folder.)"
        root = self._work_root()
        rows = []
        for name in names[-limit:]:
            try:
                size = (root / name).stat().st_size if root is not None else None
            except OSError:
                size = None
            rows.append("- ./{}{}".format(name, " ({} bytes)".format(size) if size is not None else " (no longer exists)"))
        return "\n".join(rows)

    def _roster_text(self, agent):
        """Lead: the agents it created (name, role, liveness, brief, and the last message it got from each).
        Worker: a directory of who it can message. Neither shows another agent's thinking, notes or plan."""
        with self.lock:
            others = [a for a in self.agents.values() if a.status != "retired" and a.name != agent.name]
        if not agent.lead:
            return "\n".join("- {} ({})".format(a.name, a.role) for a in others) or "(nobody else)"
        rows = []
        with self.lock:
            mail = list(agent.mailbox)
        for member in others:
            if member.lead:
                continue
            last = next((m for m in reversed(mail) if m["dir"] == "in" and m["peer"] == member.name), None)
            heard = clip(last["text"], 220).replace("\n", " ") if last else "nothing yet"
            wait = " (waits for {})".format(", ".join(member.needs)) if member.status == "queued" and member.needs else ""
            rows.append("- {} [{}] {}{} | brief you gave: {} | last message from it: {}".format(
                member.name, member.role, member.status, wait, clip(member.task, 200).replace("\n", " ") or "none", heard))
        return "\n".join(rows) or "(no agents running: you are working alone)"

    def _clock_text(self, location):
        """Today's date, local time and (lead only) the user's IP and location from the host; empty when unavailable."""
        try:
            return str(self.host.time_context_text(include_location=location) or "")
        except Exception:
            return ""

    def _usage_text(self):
        """The human's token usage report, so the lead can answer questions about it (empty when the host cannot provide it)."""
        try:
            return str(self.host.usage_context_text(self.chat_id) or "")
        except Exception:
            return ""

    def private_context(self, agent):
        with self.lock:
            plan, goal, prior = self.plan, self.goal, self.prior
        if agent.lead:
            head = ("YOUR PRIVATE CONTEXT. Only you can see this. Teammates know nothing except the briefs you wrote and the messages you sent them.\n"
                    "MODE: {}\n\nUSER REQUEST (the only goal): {}\n").format(
                "CONTINUOUS (keep improving until the human stops the team)" if self.continuous else "NORMAL (you finish the run when the goal is met and verified)",
                clip(goal, 2500) or "(none yet)")
            if prior:
                head += "\nEARLIER WORK IN THIS CHAT (already completed): {}\n".format(clip(prior, 800))
            body = ("\nYOUR PLAN:\n{}\n\nYOUR NOTES:\n{}\n\n"
                    "YOUR TEAM (liveness only; what each agent knows or did reaches you only through its messages):\n{}\n\n"
                    "YOUR RECENT MESSAGES (sent and received):\n{}\n\n"
                    "FILES YOU HAVE WRITTEN OR READ (agents may have added others: LIST the project folder):\n{}\n\n"
                    "PROJECT FOLDER: {}\n\nFINISH CHECK: {}").format(
                clip(plan, 3000) or "(no plan yet)", self._notes_text(agent), self._roster_text(agent), self._mailbox_text(agent),
                self._known_files_text(agent), self._workspace_label(), self._finish_summary_line())
            return head + body + self._clock_text(True) + self._usage_text()
        return ("YOUR PRIVATE CONTEXT. Only you can see this. You do not see the human's request, the lead's plan or any teammate's work or thinking.\n\n"
                "YOUR CURRENT TASK (stay on this and nothing else):\n{}\n\nYOUR NOTES:\n{}\n\n"
                "TEAMMATES YOU CAN MESSAGE (SAY <name>; you know only what they tell you):\n{}\n\n"
                "YOUR RECENT MESSAGES (sent and received):\n{}\n\n"
                "FILES YOU HAVE WRITTEN OR READ (teammates may have added others: LIST the project folder):\n{}\n\n"
                "PROJECT FOLDER: {}").format(
            clip(agent.task, 3500) or "(none: ask lead)", self._notes_text(agent), self._roster_text(agent), self._mailbox_text(agent),
            self._known_files_text(agent), self._workspace_label()) + self._clock_text(False)

    def _workspace_label(self):
        try:
            return str(self.host.chat_work_root(self.chat_id))
        except Exception:
            return "(unavailable)"

    def _format_inbox(self, items):
        lines = []
        for item in items:
            extra = ""
            if item.get("acknowledged") or item.get("quick_reply"):
                extra = "\n(The human already got a short acknowledgement while you were busy. Do not reply to this message on its own.)"
            lines.append("from {}: {}{}".format(item.get("from"), clip(item.get("text"), 3000), extra))
        return "\n\n".join(lines)

    def _drain(self, agent):
        items, agent.inbox = agent.inbox, []
        if agent.lead:
            with self.lock:
                self._ack_pending = False
        return items

    def _late_note(self, late):
        note = "NEW MESSAGES FOR YOU:\n" + self._format_inbox(late)
        if any(item.get("from") == "user" for item in late):
            note += ("\n\nThe human wrote while you were working and already received a short acknowledgement. Fold these messages into your work "
                     "and, when you are done with this step, send ONE full SAY user reply that covers all of them. Do not send one reply per message.")
        return note

    def _trim(self, agent):
        if len(agent.history) > MAX_HISTORY:
            del agent.history[:-MAX_HISTORY]
        while agent.history and agent.history[0].get("role") != "user":
            del agent.history[0]
        for item in agent.history:
            item["content"] = clip(item["content"], 7000)

    def _system_for(self, agent):
        if agent.lead:
            syntax = COMMON_SYNTAX.replace("{user_target}", ", user").replace("{max_actions}", str(MAX_ACTIONS_PER_TURN))
            syntax = "\n".join(line for line in syntax.split("\n") if not line.startswith(LEAD_HIDDEN_SYNTAX))
            mode = MODE_CONTINUOUS if self.continuous else MODE_FINITE
            system = LEAD_SYSTEM.replace("{max_agents}", str(MAX_SUBAGENTS)).replace("{mode_block}", mode).replace("{syntax}", syntax)
        else:
            syntax = COMMON_SYNTAX.replace("{user_target}", "").replace("{max_actions}", str(MAX_ACTIONS_PER_TURN))
            system = AGENT_SYSTEM.replace("{name}", agent.name).replace("{role}", agent.role).replace("{syntax}", syntax)
        return [{"role": "system", "content": system}, {"role": "system", "content": self.private_context(agent)}]

    def _team_signature(self):
        with self.lock:
            return (tuple((a.name, a.status, round(a.last_report_ts)) for a in self.agents.values() if not a.lead),
                    round(self.last_change_ts), len(self.channel))

    def _scheduled_review(self):
        """Reason for an unprompted lead review, or None when nothing needs the lead (saves model calls)."""
        if self.continuous:
            return "scheduled review"
        with self.lock:
            members = [a for a in self.agents.values() if not a.lead and a.status != "retired"]
        now = time.time()
        working = [a for a in members if a.status in PENDING_STATES]
        blocked = [a for a in members if a.status == "blocked"]
        if blocked and not working:
            self.block_reviews += 1
            if self.block_reviews <= BLOCK_REVIEW_LIMIT:
                self.idle_paused = False
                self.lead.heartbeat = min(self.lead.heartbeat, BLOCK_HEARTBEAT)
                return "blocked agents still need fixing: " + ", ".join(a.name for a in blocked)
        elif not blocked:
            self.block_reviews = 0
        if self.idle_paused:
            return None
        if not members and not self.lead.carry and not self.lead.inbox and self.last_change_ts == 0 and self._answered_current_user_message():
            # Question/analysis run: the lead already answered and wrote nothing, so end quietly instead of inventing more work.
            self._finish_quietly()
            return None
        if working:
            stalled = [a.name for a in working if a.status == "working" and now - a.last_activity > STALL_SECONDS]
            return "stalled agents: " + ", ".join(stalled) if stalled else None
        signature = self._team_signature()
        if signature == self.review_signature:
            self.idle_reviews += 1
            if self.idle_reviews >= IDLE_REVIEW_LIMIT:
                self.idle_paused = True
                self._activity(None, "alert", "The team is idle and the lead has neither finished nor given new work. Message the lead to continue.", ok=False)
                self._emit("state", running=True, idle_paused=True)
                return None
        else:
            self.idle_reviews = 0
        self.review_signature = signature
        return "team idle review"

    def _answered_current_user_message(self):
        with self.lock:
            return self.user_msg_count > 0 and any(count == self.user_msg_count for count, _text in self.recent_user_posts)

    def _finish_quietly(self):
        """Mark the run finished without posting a second copy of the answer the human already has."""
        with self.lock:
            last = next((m for m in reversed(self.channel) if m.get("from") == "lead" and m.get("to") == "user"), None)
        self.finish_summary = (last or {}).get("text", "")
        self._activity(self.lead, "finish", "The lead answered and finished", detail=self.finish_summary, ok=True)
        self._emit("finished", summary=self.finish_summary, files=self.files_view())
        self.stop(final_status="finished", finished=True)

    def _lead_loop(self):
        lead = self.lead
        while not self.stop_event.is_set():
            try:
                triggered = lead.wake.wait(timeout=lead.heartbeat)
                if self.stop_event.is_set():
                    break
                lead.wake.clear()
                if triggered or lead.inbox:
                    reason = CONTINUE_REASON if lead.carry and not lead.inbox else "new messages"
                else:
                    reason = self._scheduled_review()
                    if reason is None:
                        continue
                self._agent_turn(lead, reason)
            except StopRequested:
                break
            except Exception as exc:
                self._trace("loop_error", lead, where="lead loop", error=exc)
                self._note_entry(lead, "error", "Lead loop error: {}".format(clip(exc, 500)))
                self._wait(5)
            self._wait(0.3)
        if not self.finished:
            self._set_status(lead, "stopped", current="")

    def _agent_loop(self, agent):
        while not self.stop_event.is_set() and not agent.retired:
            try:
                if not agent.inbox:
                    if agent.status in WORKING_STATES:
                        self._set_status(agent, "idle", current="Waiting for work")
                    agent.wake.wait(timeout=IDLE_WAKE_SECONDS)
                    agent.wake.clear()
                    if not agent.inbox:
                        continue
                self._agent_turn(agent, "new messages")
            except StopRequested:
                break
            except Exception as exc:
                self._trace("loop_error", agent, where="agent loop", error=exc)
                self._note_entry(agent, "error", "Agent loop error: {}".format(clip(exc, 500)))
                self._wait(5)
            self._wait(0.1)
        if agent.retired:
            self._set_status(agent, "retired", current="")
        elif not self.finished:
            self._set_status(agent, "stopped", current="")

    def _launch(self, agent, resumed=False):
        agent.thread = threading.Thread(target=self._agent_loop, args=(agent,), name="kurt-agent-" + agent.name, daemon=True)
        agent.thread.start()
        if resumed and agent.status == "working" and not agent.inbox:
            agent.inbox.append({"from": "system", "text": "Agent mode restarted. Continue your task: {}".format(clip(agent.task, 1500)),
                                "ts": time.time()})
            agent.wake.set()

    def _worker_prompt(self, agent, inbox):
        return ("NEW MESSAGES FOR YOU:\n{}\n\nTake the next small step toward your current task (it is in your context). Reply with action blocks "
                "(plus at most one short line of commentary), then stop and wait for the results.").format(
            self._format_inbox(inbox) or "(none)")

    def _on_degenerate(self, agent, gen):
        """Handle a reply that degenerated into repetition. Returns True when the agent should stop trying this turn."""
        agent.strikes += 1
        agent.temperature = RETRY_TEMPERATURE
        if gen.degenerate == "reasoning":
            agent.suppress_think = True
        what = "its thinking" if gen.degenerate == "reasoning" else "its reply"
        self._activity(agent, "alert", "{}'s model got stuck repeating {}. The output was stopped and discarded ({}/{}).".format(
            agent.name, what, agent.strikes, MAX_DEGENERATE_STRIKES), ok=False)
        if agent.strikes < MAX_DEGENERATE_STRIKES:
            return False
        if agent.lead:
            agent.strikes = 0
            self._set_status(agent, "orchestrating", current="Model keeps looping: paused until the next event")
            return True
        self._block(agent, "My model repeatedly got stuck producing endless repeated text, so I stopped instead of guessing. "
                           "Please re-assign this with a smaller, simpler task.", auto=True)
        return True

    def _check_alive(self, agent):
        if self.stop_event.is_set() or agent.retired:
            raise StopRequested()

    def _agent_turn(self, agent, reason):
        agent.busy = True
        agent.restarted = False
        try:
            inbox = self._drain(agent)
            self._trace("turn_start", agent, reason=reason, inbox=[
                {"from": item.get("from"), "to": item.get("to"), "kind": item.get("kind"), "text": item.get("text"), "ts": item.get("ts")}
                for item in inbox if isinstance(item, dict)])
            if agent.lead:
                agent.heartbeat = BLOCK_HEARTBEAT if self._blocked_workers() else LEAD_HEARTBEAT
                self._set_status(agent, "orchestrating", current="Reviewing the team")
                base = self._lead_prompt(reason, inbox)
                if agent.carry:
                    base += "\n\nUNFINISHED WORK FROM YOUR PREVIOUS TURN. Continue from these results:\n" + agent.carry
                    agent.carry = ""
                max_rounds = LEAD_TOOL_ROUNDS if self._has_workers() else LEAD_SOLO_ROUNDS
            else:
                self._set_status(agent, "working", current="Starting")
                base = self._worker_prompt(agent, inbox)
                max_rounds = MAX_TOOL_ROUNDS
            extra = []
            nudges = 0
            pushes = 0
            for _round in range(max_rounds):
                self._check_alive(agent)
                prompt = base + ("\n\n" + "\n".join(extra) if extra else "")
                agent.history.append({"role": "user", "content": prompt})
                self._trim(agent)
                messages = self._system_for(agent) + [dict(item) for item in agent.history]
                gen = self._generate(agent, messages, think=not agent.suppress_think, temperature=agent.temperature)
                reasoning, answer = gen
                agent.turns += 1
                agent.last_answer = answer or ""
                if gen.degenerate:
                    if agent.history and agent.history[-1].get("role") == "user":
                        agent.history.pop()
                    if self._on_degenerate(agent, gen):
                        break
                    extra = [DEGENERATE_NOTICE]
                    continue
                agent.strikes = 0
                agent.temperature = None
                agent.suppress_think = False
                turn = parse_turn(answer)
                self._trace("turn_parsed", agent, prose=turn.prose, fabricated=turn.fabricated,
                            actions=[{"verb": item.verb, "args": item.args, "body": item.body, "closed": item.closed} for item in turn.actions])
                agent.history.append({"role": "assistant", "content": turn.clean or answer or reasoning})
                self._trim(agent)
                extra = []
                results, finished, said_to_user, stop_turn = self._execute(agent, turn)
                if agent.lead:
                    pending_user = [item for item in inbox if item.get("from") == "user"]
                    if pending_user and not said_to_user and turn.prose and not results and not self.finished:
                        self.post("lead", "user", turn.prose)
                        said_to_user = True
                    if turn.prose:
                        agent.summary = clip(turn.prose, 600)
                    if self.finished or self.stop_event.is_set():
                        break
                    if self._blocked_workers() and pushes < LEAD_BLOCK_PUSHES and _round < max_rounds - 1:
                        # A blocked teammate is still stopped: the lead must not end its turn until it has acted on it.
                        pushes += 1
                        late = self._drain(agent)
                        base = ("TOOL RESULTS:\n" + "\n\n".join(results) + "\n\n" if results else "") + self._blocker_section(reminder=True)
                        if late:
                            base += "\n\n" + self._late_note(late)
                            inbox = inbox + late
                        continue
                    used_tools = any(item.verb in TOOL_VERBS for item in turn.actions)
                    failed = any(("rejected" in item or "failed" in item) for item in results)
                    if stop_turn or not results or not (used_tools or failed):
                        break
                else:
                    if finished or stop_turn:
                        break
                    if not results:
                        if turn.actions:
                            self._set_status(agent, "idle", current="Waiting for a reply")
                            break
                        nudges += 1
                        if nudges > MAX_NUDGES:
                            self._block(agent, "I replied several times without taking any action, so I am stopping. Last thing I said: {}".format(
                                clip(turn.prose or answer, 300)), auto=True)
                            break
                        base = NUDGE
                        continue
                late = self._drain(agent)
                base = "TOOL RESULTS:\n" + "\n\n".join(results)
                if late:
                    base += "\n\n" + self._late_note(late)
                    inbox = inbox + late
            else:
                if agent.lead:
                    if base.startswith("TOOL RESULTS") and not self.finished and not self.stop_event.is_set():
                        agent.carry = clip(base, RESULT_LIMIT)
                        agent.wake.set()
                else:
                    agent.summary = "Reached the per-task round limit."
                    self._set_status(agent, "idle", current="Round limit reached")
                    self.post(agent.name, "lead", "[LIMIT] Reached my round limit on the current task. Send follow-up work if more is needed.")
        finally:
            agent.busy = False
            if not self.stop_event.is_set() and not agent.retired:
                if agent.lead:
                    self._set_status(agent, "watching", current="Waiting for the team")
                elif not agent.inbox and agent.status in WORKING_STATES:
                    self._set_status(agent, "idle", current="Waiting for work")

    def _has_workers(self):
        with self.lock:
            return any(not a.lead and a.status != "retired" for a in self.agents.values())

    def _lead_prompt(self, reason, inbox):
        parts = ["TURN REASON: {}".format(reason)]
        users = [item for item in inbox if item.get("from") == "user"]
        others = [item for item in inbox if item.get("from") != "user"]
        if users:
            parts.append("THE HUMAN WROTE {} message(s). Read them together and answer ALL of them in ONE full SAY user reply (a short acknowledgement may already have been sent, so do not repeat it), then act on any instruction:\n".format(len(users)) + self._format_inbox(users))
        if others:
            parts.append("TEAM MESSAGES:\n" + self._format_inbox(others))
        if reason == CONTINUE_REASON and not inbox:
            parts.append("No new messages. You were in the middle of a task: carry on with it now.")
        elif not inbox:
            if self.continuous:
                parts.append("No new messages. Review progress. Use WAIT if the team is busy and nothing needs you; otherwise assign the next useful work.")
            else:
                parts.append("No new messages. Check the team state and the FINISH CHECK. If the goal is met and verified, FINISH. "
                             "If the human only asked a question or for an analysis and you already answered, FINISH now. "
                             "If something the human asked for is missing, assign exactly that. If the team is busy, WAIT.")
        blockers = self._blocker_section()
        if blockers:
            parts.append(blockers)
        parts.append("Decide your next actions now.")
        return "\n\n".join(parts)

    def _blocker_section(self, reminder=False):
        """The lead's standing orders about stopped teammates ('' when nobody is blocked)."""
        blocked = self._blocked_workers()
        if not blocked:
            return ""
        rows = []
        for member in blocked:
            rows.append("- {} ({}): {} | task: {} | automatic restarts used: {}/{}".format(
                member.name, clip(member.role, 60), clip(member.blocked_reason, 500).replace("\n", " "),
                clip(member.task, 220).replace("\n", " "), member.recoveries, MAX_AUTO_RECOVERIES))
        head = ("STILL BLOCKED: you have not unblocked these yet. Act on them now." if reminder else
                "BLOCKED TEAMMATES: fixing these is your first job this turn.")
        return (head + "\n" + "\n".join(rows) + "\nDiagnose with READ or LIST, or SPAWN a debugger agent to reproduce the error, then ASSIGN the agent a rewritten concrete task "
                "(exact commands, paths and the fix). If it already failed that way, change approach: RETIRE it and SPAWN a fresh specialist. "
                "Never do the step yourself. Do not wait, and do not hand a technical obstacle to the human.")

    def _finish_gate(self):
        """(hard, soft) reasons that stand in the way of FINISH. Hard ones can never be overridden."""
        hard, soft = [], []
        if self.continuous:
            hard.append("continuous mode is on: the human asked the team to keep running until they stop it")
        with self.lock:
            members = [a for a in self.agents.values() if not a.lead and a.status != "retired"]
        busy = [a.name for a in members if a.status in PENDING_STATES or a.inbox]
        if busy:
            hard.append("still working or has unread messages: " + ", ".join(busy))
        blocked = [a.name for a in members if a.status == "blocked"]
        if blocked:
            soft.append("unresolved blockers: " + ", ".join(blocked))
        if self.last_change_ts:
            stamp = time.strftime("%H:%M:%S", time.localtime(self.last_change_ts))
            if not members:
                # A lead with no agents cannot change or run anything itself, so there is nothing for it to verify.
                if self.lead.last_report_ts <= self.last_change_ts:
                    soft.append("files were written at {}: have an agent check them, then FINISH".format(stamp))
                elif self.lead.last_result in ("FAIL", "PARTIAL"):
                    soft.append("your last check after the file change at {} failed: fix it or explain it in the final report".format(stamp))
            else:
                reporters = [a for a in list(members) + [self.lead] if a.last_report_ts > self.last_change_ts]
                others = reporters if len(members) <= 1 else [a for a in reporters if a.name != self.last_writer]
                if not others:
                    soft.append("nobody other than {} has reported since the last file change at {}: have a tester or reviewer verify the final state".format(
                        self.last_writer or "the author", stamp))
                fails = [a.name for a in reporters if a.last_result in ("FAIL", "PARTIAL")]
                if fails:
                    soft.append("reports since the last change say FAIL or PARTIAL: " + ", ".join(fails))
        return hard, soft

    def _finish_summary_line(self):
        hard, soft = self._finish_gate()
        if not hard and not soft:
            return "ready: the work looks verified. FINISH is allowed now."
        return "not ready: " + "; ".join(hard + soft)

    def _try_finish(self, agent, args, body):
        """Returns None when the run was finished, else the rejection text."""
        hard, soft = self._finish_gate()
        summary = clip(body.strip() or args.strip(), 3500) or "The goal has been completed."
        if hard:
            return "[FINISH rejected] " + "; ".join(hard) + ". Use WAIT now; you will be woken when a teammate reports."
        missing = self.missing_claimed_files(summary)
        if missing:
            soft.append("your summary mentions files that do not exist: " + ", ".join(missing[:6]))
        unverified = []
        if soft:
            self.finish_rejects += 1
            if self.finish_rejects < MAX_FINISH_REJECTS:
                return "[FINISH rejected] Not verified yet: " + "; ".join(soft) + ". Fix that (ASSIGN the right teammate) and FINISH again."
            unverified = soft
        self._finish(agent, summary, unverified)
        return None

    def _finish(self, agent, summary, unverified):
        lines = [summary.strip(), "", "Verified by the system:"]
        files = self.files_view()
        scanned, _truncated = self._scan(fresh=True)
        if scanned:
            lines.append("Files in the workspace: " + ", ".join(rel for rel, _s, _m in scanned[:20]) + (" …" if len(scanned) > 20 else ""))
        else:
            lines.append("Files in the workspace: none")
        reports = []
        with self.lock:
            members = [a for a in self.agents.values() if not a.lead and a.status != "retired"]
        for member in members:
            if member.summary:
                reports.append("- {}{}: {}".format(member.name, " ({})".format(member.last_result) if member.last_result else "",
                                                   _short(member.summary, 220)))
        if reports:
            lines.append("Team reports:")
            lines.extend(reports)
        if unverified:
            lines.append("")
            lines.append("Warning: finished with open verification points: " + "; ".join(unverified))
        text = "\n".join(lines).strip()
        self.finish_summary = text
        self._activity(agent, "finish", "The lead finished the project", detail=text, ok=not unverified)
        message = {"id": uuid.uuid4().hex[:10], "ts": round(time.time(), 3), "from": "lead", "to": "user", "text": text, "kind": "final"}
        with self.lock:
            self.channel.append(message)
        self._emit("channel", message=message)
        self._deliver_to_user(text, "lead")
        self._emit("finished", summary=text, files=files)
        self.stop(final_status="finished", finished=True)
