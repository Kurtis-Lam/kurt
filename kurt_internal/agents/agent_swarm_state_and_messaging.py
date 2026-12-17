"""AgentSwarm methods for setup, saved state, activity entries, snapshots and messages between agents."""

import kurt_agent as _agent_core
globals().update({name: value for name, value in vars(_agent_core).items() if not name.startswith("__")})

class AgentSwarmStateAndMessaging:
    def __init__(self, host, chat_id, route_info, restore=None):
        self.host = host
        self.chat_id = chat_id
        self.route_info = route_info
        self.candidates = route_info.get("candidates") or [route_info]
        self.active_candidate = 0
        self.lock = threading.RLock()
        self.epoch = uuid.uuid4().hex[:12]
        self.stop_event = threading.Event()
        self.events = deque(maxlen=MAX_EVENTS)
        self.seq = 0
        self.channel = []
        self._ack_pending = False
        self.activity = deque(maxlen=MAX_ACTIVITY)
        self.plan = ""
        self.goal = ""
        self.prior = ""
        self.decision = {}
        self.queue_lock = threading.Lock()
        self.agents = {}
        self.pending = {}
        self.cooldown_until = 0.0
        self.cooldown_reason = ""
        self.failure_streak = 0
        self.lead_trace = []
        self.lead_think_seconds = 0.0
        self.lead_tokens = 0
        self.lead_gen_seconds = 0.0
        self.file_lock = threading.Lock()
        self.last_persist = 0.0
        self.started_at = time.time()
        self.user_msg_count = 0
        self.recent_user_posts = []
        self.continuous = False
        self.finished = False
        self.finish_summary = ""
        self.finish_rejects = 0
        self.idle_paused = False
        self.idle_reviews = 0
        self.block_reviews = 0
        self.review_signature = None
        self.user_paths = set()
        self.file_state = {}
        self.terminals = []
        self.title_pending = False
        self.last_change_ts = 0.0
        self.last_writer = ""
        self.sent_log = {}
        self.streaks = {}
        self.scan_lock = threading.Lock()
        self.scan_at = 0.0
        self.scan_cache = ([], False)
        self.lead = Agent("lead", "Lead orchestrator", lead=True)
        self.agents["lead"] = self.lead
        self.restored = bool(restore)
        self.restored_finished = False
        if restore:
            self._restore(restore)

    @property
    def running(self):
        return not self.stop_event.is_set()

    @property
    def model_name(self):
        return self.candidates[min(self.active_candidate, len(self.candidates) - 1)].get("model") or ""

    @staticmethod
    def _load_notes(raw):
        notes = {}
        if isinstance(raw, dict):
            for key, item in list(raw.items())[:NOTES_LIMIT]:
                if isinstance(item, dict):
                    notes[str(key)[:60]] = {"value": str(item.get("value") or ""), "ts": float(item.get("ts") or time.time())}
        return notes

    @staticmethod
    def _load_mailbox(agent, raw):
        if isinstance(raw, list):
            for item in raw[-MAILBOX_LIMIT:]:
                if isinstance(item, dict) and item.get("text"):
                    agent.mailbox.append({"dir": "out" if item.get("dir") == "out" else "in", "peer": str(item.get("peer") or "")[:30],
                                          "text": str(item.get("text"))[:800], "ts": float(item.get("ts") or 0)})

    def _restore(self, data):
        self.goal = str(data.get("goal") or "")
        self.plan = str(data.get("plan") or "")
        self.prior = str(data.get("prior") or "")
        self.continuous = bool(data.get("continuous"))
        self.restored_finished = bool(data.get("finished"))
        decision = data.get("decision")
        if isinstance(decision, dict):
            self.decision = dict(decision)
        channel = data.get("channel")
        if isinstance(channel, list):
            self.channel = [item for item in channel if isinstance(item, dict)][-MAX_CHANNEL:]
        activity = data.get("activity")
        if isinstance(activity, list):
            for item in activity[-200:]:
                if isinstance(item, dict):
                    self.activity.append(item)
        lead_data = data.get("lead") if isinstance(data.get("lead"), dict) else {}
        self.lead.summary = str(lead_data.get("summary") or "")
        # Older saves kept one shared notebook for everybody: it now belongs to the lead alone.
        self.lead.notes = self._load_notes(lead_data.get("notes") or data.get("notes"))
        self._load_mailbox(self.lead, lead_data.get("mailbox"))
        for item in data.get("agents") or []:
            if not isinstance(item, dict) or item.get("name") == "lead" or item.get("retired"):
                continue
            name = slug(item.get("name"))
            agent = Agent(name, str(item.get("role") or "Agent")[:120], str(item.get("task") or ""))
            agent.summary = str(item.get("summary") or "")
            agent.last_result = str(item.get("result") or "")
            agent.needs = [slug(n, "") for n in (item.get("needs") or []) if n]
            agent.notes = self._load_notes(item.get("notes"))
            self._load_mailbox(agent, item.get("mailbox"))
            if item.get("status") == "queued" and not self.restored_finished:
                agent.status = "queued"
            else:
                agent.status = "working" if item.get("status") in ("working", "retrying", "waiting") and not self.restored_finished else "idle"
            self.agents[name.lower()] = agent
        for row in data.get("files") or []:
            if isinstance(row, dict) and row.get("path"):
                self.file_state[str(row["path"])] = {"by": str(row.get("by") or ""), "ts": float(row.get("ts") or 0),
                                                     "size": int(row.get("size") or 0), "rel": str(row["path"]),
                                                     "output": bool(row.get("output")), "mime": str(row.get("mime") or ""),
                                                     "area": str(row.get("area") or "work")}
        terminals = data.get("terminals")
        if isinstance(terminals, list):
            self.terminals = [dict(item) for item in terminals if isinstance(item, dict)][-8:]

    def start(self, first_message, message_id="", continuous=None):
        self._trace("start", model=self.model_name, route=self.route_info.get("route"),
                    candidates=[item.get("member_label") or item.get("model") for item in self.candidates],
                    restored=self.restored, restored_finished=self.restored_finished, continuous=continuous,
                    team=[agent.name for agent in self.agents.values()], first_message=first_message)
        self.lead.thread = threading.Thread(target=self._lead_loop, name="kurt-agent-lead", daemon=True)
        self.lead.thread.start()
        for agent in list(self.agents.values()):
            if not agent.lead and agent.status != "queued":
                self._launch(agent, resumed=True)
        if self.restored and not self.restored_finished:
            self.lead.inbox.append({"from": "system", "text": "Agent mode was restarted. Review your restored plan, notes and team, then continue the work.", "ts": time.time()})
        self._emit("state", running=True)
        self.user_message(first_message, message_id, continuous)
        self._release_queued()

    def _release_queued(self):
        """Start queued agents whose dependencies are done, handing each one the reports it waited for."""
        with self.queue_lock:
            with self.lock:
                waiting = [a for a in self.agents.values() if a.status == "queued" and not a.retired]
            for member in waiting:
                deps = [self.agents.get(n.lower()) for n in member.needs]
                if any(dep is not None and dep.status not in SETTLED_STATES for dep in deps):
                    continue
                reports = [(dep.name, dep.summary) for dep in deps if dep is not None and dep.summary]
                self._set_status(member, "working", current="Starting")
                self._activity(self.lead, "spawn", "Started {}: its dependencies are done".format(member.name),
                               detail="Waited for: " + ", ".join(member.needs))
                self._launch(member)
                self.post("lead", member.name, member.task, kind="assignment")
                for name, report in reports:
                    self._post(name, member.name, "[Report you were waiting for] " + clip(report, 2500))

    def stop(self, final_status="stopped", finished=False):
        if finished:
            self.finished = True
        self.stop_event.set()
        for agent in list(self.agents.values()):
            agent.wake.set()
        for approval_id in list(self.pending):
            with self.host.lock:
                pending = self.host.pending_approvals.get(approval_id)
                if pending and pending.get("approved") is None:
                    pending["approved"] = False
                    pending["event"].set()
        for agent in list(self.agents.values()):
            if agent.status != "retired":
                self._set_status(agent, final_status, current="")
        self._emit("state", running=False, finished=self.finished)
        self._persist(force=True)

    def _trace(self, event, agent=None, **fields):
        recorder = getattr(self.host, "trace", None)
        if recorder is None:
            return
        try:
            if agent is not None:
                fields["agent"] = getattr(agent, "name", str(agent))
            recorder(self.chat_id, "agent." + event, **fields)
        except Exception:
            pass

    def _emit(self, kind, **payload):
        with self.lock:
            self.seq += 1
            event = {"seq": self.seq, "ts": round(time.time(), 3), "type": kind}
            event.update(payload)
            self.events.append(event)
        if kind not in ("entry", "agent"):
            self._trace("event." + kind, seq=event["seq"], **payload)
        if kind != "entry":
            self._persist()

    def _entry_view(self, entry, limit=EVENT_TEXT_LIMIT):
        text = entry["text"] if entry["kind"] == "thinking" else clip_tail(entry["text"], limit)
        return {"id": entry["id"], "kind": entry["kind"], "text": text,
                "ts": entry["ts"], "done": entry["done"]}

    def _entry_open(self, agent, kind, text=""):
        entry = {"id": uuid.uuid4().hex[:10], "kind": kind, "text": str(text), "ts": time.time(), "done": False, "emitted": 0.0}
        with self.lock:
            agent.entries.append(entry)
        self._entry_emit(agent, entry, force=True)
        return entry

    def _entry_emit(self, agent, entry, force=False, done=False):
        now = time.time()
        agent.last_activity = now
        if done:
            entry["done"] = True
            if not entry.get("traced"):
                entry["traced"] = True
                self._trace("entry", agent, entry_kind=entry["kind"], entry_id=entry["id"], text=entry["text"],
                            seconds=round(now - entry["ts"], 3))
        if not (force or done) and now - entry["emitted"] < 0.4:
            return
        entry["emitted"] = now
        self._emit("entry", agent=agent.name, entry=self._entry_view(entry))

    def _entry_set(self, agent, entry, text, done=True):
        entry["text"] = str(text)
        self._entry_emit(agent, entry, force=True, done=done)

    def _note_entry(self, agent, kind, text):
        entry = self._entry_open(agent, kind, text)
        self._entry_emit(agent, entry, done=True)
        return entry

    def _trace_lead_thinking(self, reasoning, seconds, answer=""):
        text = str(reasoning or "").strip()
        say = str(answer or "").strip()
        if not text and not say:
            return
        with self.lock:
            if text:
                self.lead_trace.append({"kind": "thinking", "text": "Thinking", "ok": None, "detail": text})
                self.lead_think_seconds += max(0.0, float(seconds))
            if say:
                self.lead_trace.append({"text": clip(say, 500), "detail": "", "ok": None, "say": True})
            del self.lead_trace[:-60]

    def _note_lead_generation(self, tokens, seconds):
        with self.lock:
            self.lead_tokens += max(0, int(tokens))
            self.lead_gen_seconds += max(0.0, float(seconds))

    def _take_lead_stats(self):
        with self.lock:
            tokens, seconds = self.lead_tokens, self.lead_gen_seconds
            self.lead_tokens, self.lead_gen_seconds = 0, 0.0
        if tokens <= 0 or seconds <= 0:
            return {}
        return {"thought_seconds": round(seconds, 1), "tokens_per_second": round(tokens / seconds, 1), "tokens_estimated": True}

    def _take_lead_trace(self):
        with self.lock:
            items, seconds = list(self.lead_trace), self.lead_think_seconds
            self.lead_trace, self.lead_think_seconds = [], 0.0
        return items, seconds

    def _activity(self, agent, kind, text, detail="", ok=None):
        item = {"id": uuid.uuid4().hex[:10], "ts": round(time.time(), 3), "agent": agent.name if agent else "system",
                "kind": kind, "text": _short(text, 260), "detail": clip(detail, 2500), "ok": ok}
        with self.lock:
            self.activity.append(item)
            if agent is not None and agent.lead and kind in ("run", "read", "write", "list", "search"):
                self.lead_trace.append({"text": item["text"], "detail": item["detail"], "ok": ok})
                del self.lead_trace[:-40]
        if agent is not None:
            agent.last_activity = time.time()
        self._emit("activity", item=item)
        return item

    def _set_status(self, agent, status, task=None, current=None):
        previous = agent.status
        changed = previous != status
        if changed:
            self._trace("status", agent, status=status, previous=previous, task=task if task is not None else agent.task,
                        current=current if current is not None else agent.current)
        agent.status = status
        if task is not None:
            agent.task = task
            changed = True
        if current is not None and current != agent.current:
            agent.current = current
            agent.cur_emit = time.time()
            changed = True
        agent.last_activity = time.time()
        if changed:
            self._emit("agent", agent=self._agent_view(agent, entries=0))

    def _set_current(self, agent, text, force=False):
        text = _short(text, 160)
        now = time.time()
        if text == agent.current or not (force or now - agent.cur_emit > 0.5):
            return
        agent.current = text
        agent.cur_emit = now
        self._emit("agent", agent=self._agent_view(agent, entries=0))

    def _notes_view(self, agent, cap=600):
        with self.lock:
            rows = sorted(agent.notes.items(), key=lambda pair: pair[1]["ts"], reverse=True)
        return [{"key": key, "value": clip(item["value"], cap), "ts": item["ts"]} for key, item in rows]

    def _agent_view(self, agent, entries=25, text_cap=4000):
        with self.lock:
            items = list(agent.entries)[-entries:] if entries else []
            files = list(agent.files)[-12:]
            peers = sorted({m["peer"] for m in agent.mailbox if m["peer"] not in ("user", "system", "all")})
        view = {"name": agent.name, "role": agent.role, "task": clip(agent.task, 1200), "status": agent.status,
                "current": agent.current, "summary": clip(agent.summary, 800), "turns": agent.turns,
                "retry_at": agent.retry_at, "lead": agent.lead, "files": files, "result": agent.last_result,
                "blocked": clip(agent.blocked_reason, 400), "report_ts": agent.last_report_ts,
                "strikes": agent.strikes, "recoveries": agent.recoveries, "needs": list(agent.needs), "peers": peers,
                "notes_n": len(agent.notes), "entries": [self._entry_view(item, text_cap) for item in items]}
        if entries:
            view["notes"] = self._notes_view(agent)
        return view

    def files_view(self):
        with self.lock:
            rows = [{"path": item.get("rel") or key, "by": item.get("by", ""), "ts": item.get("ts", 0), "size": item.get("size", 0),
                     "output": bool(item.get("output")), "mime": item.get("mime", ""), "area": item.get("area", "work")}
                    for key, item in self.file_state.items()]
        rows.sort(key=lambda row: row["ts"], reverse=True)
        return rows[:200]

    def snapshot(self):
        with self.lock:
            agents = [self._agent_view(agent) for agent in self.agents.values() if agent.status != "retired"]
            channel = list(self.channel)[-150:]
            approvals = list(self.pending.values())
            activity = list(self.activity)[-300:]
            return {"running": self.running, "finished": self.finished, "finish_summary": self.finish_summary,
                    "continuous": self.continuous, "idle_paused": self.idle_paused, "goal": self.goal, "plan": self.plan,
                    "decision": self.decision, "channel": channel, "activity": activity, "files": self.files_view(),
                    "agents": agents, "approvals": approvals, "terminals": list(self.terminals)[-8:],
                    "cooldown_until": self.cooldown_until, "cooldown_reason": self.cooldown_reason,
                    "model": self.model_name, "seq": self.seq, "started_at": self.started_at, "now": time.time(),
                    "chat": chat_history(self.host, self.chat_id)}

    def events_since(self, after, epoch=""):
        with self.lock:
            first = self.events[0]["seq"] if self.events else self.seq + 1
            if epoch != self.epoch or after < 0 or after < first - 1 or after > self.seq:
                return {"seq": self.seq, "epoch": self.epoch, "running": self.running, "snapshot": self.snapshot(), "events": []}
            events = [event for event in self.events if event["seq"] > after][:800]
            seq = events[-1]["seq"] if events else self.seq
            return {"seq": seq, "epoch": self.epoch, "running": self.running, "finished": self.finished,
                    "continuous": self.continuous, "idle_paused": self.idle_paused, "events": events,
                    "now": time.time(), "cooldown_until": self.cooldown_until, "cooldown_reason": self.cooldown_reason}

    def _notes_state(self, agent):
        return {key: {"value": clip(item["value"], 4000), "ts": item["ts"]} for key, item in agent.notes.items()}

    def state_for_persistence(self):
        with self.lock:
            agents = []
            for agent in self.agents.values():
                if agent.lead:
                    continue
                agents.append({"name": agent.name, "role": agent.role, "task": clip(agent.task, TASK_LIMIT), "status": agent.status,
                               "summary": clip(agent.summary, 1500), "retired": agent.retired, "result": agent.last_result,
                               "needs": list(agent.needs), "notes": self._notes_state(agent), "mailbox": list(agent.mailbox)[-20:]})
            lead_entries = [self._entry_view(item, 1500) for item in list(self.lead.entries)[-8:]]
            return {"goal": self.goal, "plan": self.plan, "prior": self.prior, "decision": self.decision,
                    "channel": list(self.channel)[-120:], "activity": list(self.activity)[-120:], "agents": agents,
                    "running": self.running, "finished": self.finished, "finish_summary": self.finish_summary,
                    "continuous": self.continuous, "files": self.files_view(), "terminals": list(self.terminals)[-8:],
                    "updated": time.time(),
                    "lead": {"summary": self.lead.summary, "entries": lead_entries, "notes": self._notes_state(self.lead),
                             "mailbox": list(self.lead.mailbox)[-20:]}}

    def _persist(self, force=False):
        now = time.time()
        if not force and now - self.last_persist < PERSIST_INTERVAL:
            return
        self.last_persist = now
        try:
            state = self.state_for_persistence()
            chat = self.host.get_chat(self.chat_id)
            if chat is not None:
                with self.host.lock:
                    chat["agent"] = state
                    chat["updated"] = time.time()
                self.host.save_chats()
        except Exception:
            pass

    def _find(self, name):
        key = str(name or "").strip().lower()
        with self.lock:
            agent = self.agents.get(key)
        return agent if agent and agent.status != "retired" else None

    def _work_root(self):
        try:
            return Path(self.host.chat_work_root(self.chat_id)).resolve()
        except Exception:
            return None

    def _scan(self, fresh=False):
        """Bounded walk of the project workspace: ([(relative path, size, mtime_ns)], truncated)."""
        now = time.time()
        with self.scan_lock:
            if not fresh and now - self.scan_at < 1.0:
                return self.scan_cache
            root = self._work_root()
            items, truncated = list_workspace(root, FILE_SCAN_LIMIT) if root is not None else ([], False)
            self.scan_cache = (items, truncated)
            self.scan_at = time.time()
            return self.scan_cache

    def workspace_files_text(self, limit=FILE_LIST_LIMIT):
        items, truncated = self._scan()
        if not items:
            return "(none yet: the project workspace is empty. Nothing has been created, so do not assume any file exists.)"
        written = {}
        with self.lock:
            for key, info in self.file_state.items():
                written[info.get("rel") or key] = info.get("by", "")
        rows = []
        for rel, size, _mtime in items[:limit]:
            by = " by {}".format(written[rel]) if rel in written else ""
            rows.append("- ./{} ({} bytes{})".format(rel, size, by))
        if len(items) > limit or truncated:
            rows.append("- … more files not shown")
        return "\n".join(rows)

    def _file_exists(self, name):
        root = self._work_root()
        if root is None:
            return True
        try:
            if (root / name).exists():
                return True
        except OSError:
            return True
        items, truncated = self._scan(fresh=True)
        base = name.rsplit("/", 1)[-1].lower()
        wanted = name.lower()
        for rel, _size, _mtime in items:
            low = rel.lower()
            if low == wanted or low.endswith("/" + wanted) or low.rsplit("/", 1)[-1] == base:
                return True
        return truncated

    def missing_claimed_files(self, text):
        return [name for name in claimed_files(text) if not self._file_exists(name)]

    def _signature(self):
        items, _truncated = self._scan(fresh=True)
        return tuple(items)

    def _rel(self, path):
        root = self._work_root()
        try:
            return Path(path).resolve().relative_to(root).as_posix() if root is not None else str(path)
        except ValueError:
            return str(path)

    def _within_scope(self, path):
        try:
            path = Path(path).resolve()
        except OSError:
            return False
        roots = []
        root = self._work_root()
        if root is not None:
            roots.append(root)
        try:
            roots.append(Path(self.host.chat_workspace(self.chat_id)).resolve())
        except Exception:
            pass
        for base in roots:
            try:
                path.relative_to(base)
                return True
            except ValueError:
                continue
        text = str(path)
        return any(text == allowed or text.startswith(allowed.rstrip("/\\") + os.sep) for allowed in self.user_paths)

    def _remember_user_paths(self, text):
        for token in re.findall(r"(?:~|/|[A-Za-z]:[\\/])[^\s\"'<>|`]*", str(text or "")):
            token = token.rstrip(".,;:)]}")
            if len(token) < 3:
                continue
            try:
                self.user_paths.add(str(Path(token).expanduser().resolve()))
            except (OSError, RuntimeError):
                continue

    def post(self, sender, target, text, kind="message"):
        message, _reason = self._post(sender, target, text, kind)
        return message

    def _norm(self, text):
        return " ".join(re.sub(r"[^a-z0-9 ]+", " ", str(text).lower()).split())

    def _remember(self, agent, direction, peer, text, ts):
        """Write a message into one agent's own mailbox: the only record of a conversation that agent has."""
        if agent is None:
            return
        agent.mailbox.append({"dir": direction, "peer": peer, "text": clip(text, 800), "ts": ts})

    def _post(self, sender, target, text, kind="message", checked=False):
        """Deliver a message. With ``checked`` duplicates, floods and ping-pong are suppressed: (message|None, reason)."""
        text = clip(str(text or "").strip(), 4000)
        if not text:
            return None, "empty"
        target = str(target or "all").strip()
        lowered = target.lower()
        if lowered in ("user", "human") and sender != "lead":
            lowered = "lead"
            text = "(for the user) " + text
        recipients = []
        if lowered in ("all", "everyone", "team", "*"):
            lowered = "all"
            with self.lock:
                recipients = [a for a in self.agents.values() if a.status != "retired" and not a.retired and a.name.lower() != str(sender).lower()]
        elif lowered in ("user", "human"):
            lowered = "user"
        else:
            recipient = self._find(lowered)
            if recipient is None:
                text = "(undeliverable: no active agent named '{}') {}".format(target, text)
                lowered = "lead" if sender != "lead" else "all"
                recipient = self._find(lowered) if lowered != "all" else None
            if lowered == "all":
                with self.lock:
                    recipients = [a for a in self.agents.values() if a.status != "retired" and not a.retired and a.name.lower() != str(sender).lower()]
            elif recipient is not None:
                recipients = [recipient]
        if lowered == "user" and kind != "quick" and self._is_repeat_for_user(text):
            return None, "That message repeats what the human was already told."
        if checked and sender not in ("user", "system"):
            reason = self._chatter_block(sender, lowered, text)
            if reason:
                return None, reason
        message = {"id": uuid.uuid4().hex[:10], "ts": round(time.time(), 3), "from": sender, "to": lowered, "text": text, "kind": kind}
        with self.lock:
            self.channel.append(message)
            if len(self.channel) > MAX_CHANNEL:
                del self.channel[:-MAX_CHANNEL]
        self._emit("channel", message=message)
        sender_agent = self.agents.get(str(sender).lower())
        self._remember(sender_agent, "out", lowered, text, message["ts"])
        if lowered == "user":
            self._deliver_to_user(text, sender, attach=kind != "quick")
        for recipient in recipients:
            self._remember(recipient, "in", sender, text, message["ts"])
            recipient.inbox.append(message)
            recipient.wake.set()
        return message, ""

    def _chatter_block(self, sender, target, text):
        """Reason a team message must be suppressed (duplicate, flood or ping-pong), else ''."""
        now = time.time()
        norm = self._norm(text)
        with self.lock:
            log = [item for item in self.sent_log.get(sender, []) if now - item[0] < 600]
            for _ts, earlier_target, earlier in log[-6:]:
                if earlier_target == target and self._same_message(norm, earlier):
                    self.sent_log[sender] = log
                    return "That duplicates a message you already sent. Do not repeat yourself: act on your task or wait for a reply."
            if len([item for item in log if now - item[0] < POST_WINDOW]) >= POST_LIMIT:
                self.sent_log[sender] = log
                return "You are sending too many messages. Stop messaging and do your task, or report DONE / BLOCKED."
            if target not in ("all", "user", "lead") and target != sender:
                key = frozenset((sender, target))
                if self.streaks.get(key, 0) >= PINGPONG_LIMIT:
                    self.sent_log[sender] = log
                    return ("You and {} have exchanged {} messages without either of you doing any work. Stop chatting: act on your task, "
                            "or report DONE / BLOCKED to lead.").format(target, PINGPONG_LIMIT)
                self.streaks[key] = self.streaks.get(key, 0) + 1
            log.append((now, target, norm))
            self.sent_log[sender] = log[-30:]
        return ""

    @staticmethod
    def _same_message(norm, earlier):
        """Near-identical text. Messages whose numbers differ ("bug 3" / "bug 4") are different messages."""
        if norm == earlier:
            return True
        if re.findall(r"\d+", norm) != re.findall(r"\d+", earlier):
            return False
        return difflib.SequenceMatcher(None, norm, earlier).ratio() >= DUPLICATE_RATIO

    def _note_work(self, agent):
        with self.lock:
            for key in [key for key in self.streaks if agent.name in key]:
                self.streaks[key] = 0

    def _is_repeat_for_user(self, text):
        norm = self._norm(text)
        with self.lock:
            recent = [item for item in self.recent_user_posts if item[0] == self.user_msg_count][-4:]
            for _count, earlier in recent:
                if norm == earlier or difflib.SequenceMatcher(None, norm, earlier).ratio() >= 0.8:
                    return True
            self.recent_user_posts.append((self.user_msg_count, norm))
            del self.recent_user_posts[:-12]
        return False

    def _deliver_to_user(self, text, sender="lead", attach=True):
        chat = self.host.get_chat(self.chat_id)
        record = {"role": "assistant", "content": text, "model": self.model_name, "route": self.route_info.get("route", ""),
                  "agent_mode": True, "agent": sender, "message_id": uuid.uuid4().hex}
        if attach and sender == "lead":
            worklog, seconds = self._take_lead_trace()
            record["stats"] = self._take_lead_stats()
            flat_text = re.sub(r"\s+", " ", str(text or "")).strip().lower()
            def _duplicates_final(item):
                if not item.get("say"):
                    return False
                said = re.sub(r"\s+", " ", str(item.get("text") or "")).strip().lower()
                return bool(said) and bool(flat_text) and (said[:80] in flat_text or flat_text[:80] in said)
            worklog = [item for item in worklog if not _duplicates_final(item)]
            if worklog:
                record["worklog"] = worklog
                record["reasoning"] = "\n\n".join(item["detail"] for item in worklog if item.get("kind") == "thinking")
                record["thinking_seconds"] = round(seconds, 1)
        elif not attach:
            record["quick"] = True
        if chat is not None:
            with self.host.lock:
                chat["messages"].append(record)
                chat["updated"] = time.time()
            self.host.save_chats()
        self._emit("chat", message=record)

    def set_continuous(self, value, by="user"):
        value = bool(value)
        if value == self.continuous:
            return
        self.continuous = value
        self._emit("mode", continuous=value)
        self._activity(None, "mode", "Continuous mode turned {}".format("on: the team keeps working until you stop it" if value else "off: the team stops when the lead finishes the project"))
        self.idle_paused = False
        self.idle_reviews = 0
        notice = ("MODE CHANGED by the human: CONTINUOUS is now ON. Do not FINISH; keep improving the work until the human stops you." if value else
                  "MODE CHANGED by the human: CONTINUOUS is now OFF. Finish the project once it is complete and verified, then use FINISH.")
        self.lead.inbox.append({"from": "system", "text": notice, "ts": time.time()})
        self.lead.wake.set()
        self._persist(force=True)

    def _generate_title_for_prompt(self, text):
        entered = False
        try:
            self.host.agent_gate.enter()
            entered = True
            title = self.host.generate_chat_title(text, "", self.model_name)
        except Exception:
            title = ""
        finally:
            if entered:
                self.host.agent_gate.exit()
        if title:
            chat = self.host.get_chat(self.chat_id)
            if chat is not None:
                with self.host.lock:
                    changed = chat.get("title") in (None, "", "New conversation")
                    if changed:
                        chat["title"] = title
                        chat["updated"] = time.time()
                if changed:
                    self.host.save_chats()
                    self._emit("title", title=title)
        with self.lock:
            self.title_pending = False

    def user_message(self, text, message_id="", continuous=None, notify_lead=True):
        text = str(text or "").strip()
        if not text:
            return
        chat = self.host.get_chat(self.chat_id)
        record = {"role": "user", "content": text, "agent_mode": True, "message_id": message_id or uuid.uuid4().hex}
        create_title = False
        if chat is not None:
            with self.host.lock:
                chat["messages"].append(record)
                chat["updated"] = time.time()
                if chat.get("title") in (None, "", "New conversation") and not self.title_pending:
                    self.title_pending = True
                    create_title = True
            self.host.save_chats()
        if create_title:
            threading.Thread(target=self._generate_title_for_prompt, args=(text,),
                             name="kurt-agent-title", daemon=True).start()
        if not self.goal:
            self.goal = clip(text, 4000)
        elif self.restored_finished and self.restored:
            self.goal = clip("{}\n\n(Earlier, already completed: {})".format(text, clip(self.goal, 600)), 4000)
            self.restored_finished = False
        self._remember_user_paths(text)
        with self.lock:
            self.user_msg_count += 1
        if continuous is None:
            continuous = detect_continuous(text)
        if continuous is not None:
            self.set_continuous(continuous)
        self.idle_paused = False
        self.idle_reviews = 0
        message = {"id": uuid.uuid4().hex[:10], "ts": round(time.time(), 3), "from": "user", "to": "lead", "text": text, "kind": "user"}
        with self.lock:
            self.channel.append(message)
        self._emit("chat", message=record)
        self._emit("channel", message=message)
        self._remember(self.lead, "in", "user", text, message["ts"])
        if not notify_lead:
            return
        busy = self.lead.busy
        send_ack = False
        if busy:
            with self.lock:
                send_ack = not self._ack_pending
                self._ack_pending = True
            message["acknowledged"] = True
        self.lead.inbox.append(message)
        self.lead.wake.set()
        if send_ack:
            threading.Thread(target=self._quick_reply, args=(message,), name="kurt-agent-quick", daemon=True).start()

    def _wait(self, seconds):
        return not self.stop_event.wait(seconds)

    def _wait_cooldown(self, agent):
        while not self.stop_event.is_set():
            remaining = self.cooldown_until - time.time()
            if remaining <= 0:
                return
            agent.retry_at = self.cooldown_until
            if agent.status != "retrying":
                self._set_status(agent, "retrying", current="Waiting to retry the model request")
            self.stop_event.wait(min(1.0, remaining))
        raise StopRequested()
