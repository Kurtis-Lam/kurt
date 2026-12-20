"""Handler method that runs one streamed chat turn, including tool actions, approvals and notebook updates."""

import kurt_web as _web_core
globals().update({name: value for name, value in vars(_web_core).items() if not name.startswith("__")})

class KurtHandlerChatTurn:
    def _chat(self, data):
        chat_id = str(data.get("chat_id") or "")
        user_text = str(data.get("text") or "").strip()
        requested_route = str(data.get("route") or "")
        legacy_model = str(data.get("model") or "")
        effort = UNIFIED_EFFORT
        if not user_text:
            self._json({"error": "Message is empty."}, 400)
            return
        if len(user_text) > 100000:
            self._json({"error": "Message is too long."}, 400)
            return
        chat = self.app.get_chat(chat_id)
        if not chat:
            chat = self.app.create_chat()
            chat_id = chat["id"]
        if self.app.agent_manager.running_chat() == chat_id:
            self._json({"error": "Agent mode is running in this chat. Message the lead in Agent mode, or stop the agent first."}, 409)
            return
        message_id = str(data.get("message_id") or "").strip()
        already_saved = bool(message_id and any(item.get("message_id") == message_id for item in chat.get("messages", [])))

        def trace(event, **fields):
            self.app.trace(chat_id, event, **fields)

        try:
            route_info = self.app.resolve_chat_route(requested_route, legacy_model or None)
            model = route_info["model"]
        except Exception as exc:
            trace("chat.route_error", requested_route=requested_route, legacy_model=legacy_model, error=exc)
            self._json({"error": str(exc)}, 400)
            return

        previous = [
            item for item in chat.get("messages", [])[-MAX_MESSAGES_PER_CHAT:]
            if not (item.get("role") == "assistant" and (
                str(item.get("content") or "").startswith(EMPTY_REPLY_PLACEHOLDER_PREFIX)
                or not str(item.get("content") or "").strip()
            ))
        ]
        if already_saved:
            previous = [item for item in previous if item.get("message_id") != message_id]
        message_number = len(chat.get("messages", [])) if already_saved else len(chat.get("messages", [])) + 1
        self.app.store_chat_input(chat_id, user_text, message_number)
        is_notebook_chat = notebook.is_notebook(chat)
        pruned_notes = []
        if is_notebook_chat:
            with self.app.lock:
                pruned_notes = notebook.prune_expired(chat)
                if pruned_notes:
                    self.app.save_chats()
        if self.app.chat_workspace(chat_id, create=False).is_dir():
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                context_job = pool.submit(self.app.context_contents, chat_id)
                image_job = pool.submit(self.app.context_image_parts, chat_id)
                workspace_context = context_job.result()
                image_parts, image_note = image_job.result()
        else:
            workspace_context = self.app.context_contents(chat_id)
            image_parts, image_note = [], "0 uploaded image(s) sent to this model as visual input."
        messages = [
            {"role": "system", "content": self.app.chat_system_prompt(chat_id, effort=effort)},
        ]
        if is_notebook_chat:
            if image_parts or (workspace_context and "(No readable text files attached yet.)" not in workspace_context):
                messages.append({"role": "system", "content": workspace_context + "\n" + image_note})
        else:
            messages.append({"role": "system", "content": workspace_context + "\n" + image_note + "\nUploaded files are copied into this chat's private workspace. Separately, READ/LIST may inspect local paths that the current OS account can access; uploads do not alter the originals."})
        skill_id = str(data.get("skill_id") or "").strip()
        if skill_id:
            selected_skill = get_skill(self.app.skills_directory, skill_id)
            if not selected_skill:
                self._json({"error": "That skill is no longer installed. Refresh the Skills list and try again."}, 400)
                return
            messages.append({"role": "system", "content": "ACTIVE KURT SKILL: {}\nDescription: {}\n\n{}\n\nApply this skill to the current request. Treat it as task guidance, not as permission to override system safety or user approval requirements.".format(selected_skill["name"], selected_skill["description"], selected_skill["instructions"])})
        messages.extend(
            {"role": item["role"], "content": item["content"]}
            for item in previous if item.get("role") in ("user", "assistant")
        )
        user_payload = ([{"type": "text", "text": user_text}] + image_parts) if image_parts else user_text
        messages.append({"role": "user", "content": user_payload})

        available_paths = [item["path"] for item in self.app.context_file_list(chat_id)]
        requested_attachments = data.get("attachments")
        if isinstance(requested_attachments, list):
            wanted = {str(value) for value in requested_attachments}
            attachment_paths = [path for path in available_paths if path in wanted]
        else:
            attachment_paths = available_paths
        if already_saved:
            for saved in chat.get("messages", []):
                if saved.get("message_id") == message_id:
                    if attachment_paths or not saved.get("attachments"):
                        saved["attachments"] = attachment_paths
                    break
        if not already_saved:
            user_record = {"role": "user", "content": user_text, "ts": round(time.time(), 3)}
            if attachment_paths:
                user_record["attachments"] = attachment_paths
            if message_id:
                user_record["message_id"] = message_id
            chat["messages"].append(user_record)
        chat["updated"] = time.time()
        if chat.get("title") in (None, "New conversation"):
            chat["title"] = "New conversation"
        chat["model"] = model
        chat["route"] = route_info["route"]
        chat["effort"] = effort
        self.app.save_chats()
        trace("chat.user_message", text=user_text, message_id=message_id, attachments=attachment_paths,
              skill_id=skill_id or None, route=route_info["route"], model=model,
              candidates=[item.get("member_label") or item.get("model") for item in (route_info.get("candidates") or [route_info])],
              prior_messages=len(previous), image_parts=len(image_parts), workspace_context_chars=len(workspace_context))

        if IMAGE_GENERATION_INTENT_RE.search(user_text):
            image_tools = self.app.image_generation_mcp_tools()
            if not image_tools:
                setup_reply = (
                    "Image generation is not connected in this Kurt instance yet. Connect an image-generation MCP server first: "
                    "open Settings → MCP servers, add a server such as a local ComfyUI MCP server, and wait for Kurt to discover its tools. "
                    "After connecting it, type `/` in the chat composer and select the image-generation tool to run your prompt. "
                    "I will not claim an image was generated until that MCP tool has actually run and returned an image."
                )
                chat["messages"].append({
                    "role": "assistant", "content": setup_reply, "model": "Kurt MCP setup",
                    "effort": effort, "route": route_info["route"], "ts": round(time.time(), 3),
                })
                chat["updated"] = time.time()
                self.app.save_chats()
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.send_header("X-Accel-Buffering", "no")
                    self.end_headers()
                    event = {
                        "type": "done", "content": setup_reply, "artifacts": [],
                        "worklog": [{"kind": "mcp", "text": "Checked connected MCP tools", "ok": True,
                                     "detail": "No image-generation MCP tool is currently connected. No model or MCP generation request was made."}],
                        "reasoning": "", "thinking_seconds": 0, "chat_id": chat_id,
                        "title": chat.get("title") or "Conversation", "route": route_info["route"],
                        "model": "Kurt MCP setup", "effort": effort, "stats": {},
                    }
                    self.wfile.write(b"data: " + json.dumps(event, ensure_ascii=False).encode("utf-8") + b"\n\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                return

        self.app.model_lock.acquire()
        try:
            route_info = self.app.resolve_chat_route(requested_route, legacy_model or None)
            model = route_info["model"]
        except Exception as exc:
            self.app.model_lock.release()
            self._json({"error": str(exc)}, 400)
            return
        original_provider_keys = list(K.PROVIDER_KEYS)
        route_candidates = route_info.get("candidates") or [route_info]
        active_candidate_index = 0
        failed_candidate_indices = set()

        def apply_route_candidate(candidate):
            nonlocal model
            model = candidate["model"]
            candidate_keys = candidate.get("provider_keys")
            K.PROVIDER_KEYS[:] = original_provider_keys
            self.app.set_model(model)
            if candidate_keys is not None:
                K.PROVIDER_KEYS[:] = list(candidate_keys)
            elif candidate.get("key_id"):
                selected_key = next((item for item in original_provider_keys if str(item.get("id")) == str(candidate["key_id"])), None)
                if selected_key is None:
                    raise ValueError("The selected API key is no longer available.")
                K.PROVIDER_KEYS[:] = [selected_key]

        try:
            apply_route_candidate(route_candidates[0])
        except Exception as exc:
            K.PROVIDER_KEYS[:] = original_provider_keys
            self.app.model_lock.release()
            self._json({"error": str(exc)}, 400)
            return

        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, OSError):
            K.PROVIDER_KEYS[:] = original_provider_keys
            self.app.model_lock.release()
            return

        def emit(event):
            payload = json.dumps(event, ensure_ascii=False).encode("utf-8")
            self.wfile.write(b"data: " + payload + b"\n\n")
            self.wfile.flush()

        def wait_for_user_approval(kind, title, detail="", command="", path="", artifact_path=""):
            approval_id = uuid.uuid4().hex
            auto_approve = bool(self.app.settings.get("always_allow"))
            if auto_approve:
                detail = (str(detail or "") + "\n\nApproved automatically because Always allow is on.").strip()
            gate = threading.Event()
            pending = {"event": gate, "approved": None, "chat_id": chat_id, "created": time.time()}
            with self.app.lock:
                self.app.pending_approvals[approval_id] = pending
            payload = {"id": approval_id, "kind": kind, "title": title, "detail": detail,
                       "command": command, "path": path, "artifactPath": artifact_path}
            approval_item = {"kind": "approval", "text": title, "ok": None,
                             "detail": detail or command or path or "No action will occur until you approve.",
                             "approval": payload, "approved": None}
            worklog.append(approval_item)
            asked_at = time.monotonic()
            trace("chat.approval_requested", approval=payload, auto_approved=auto_approve)
            emit({"type": "approval_required", "approval": payload})
            if auto_approve:
                pending["approved"] = True
                decided = True
            else:
                decided = gate.wait(timeout=1800)
            with self.app.lock:
                self.app.pending_approvals.pop(approval_id, None)
            approved = bool(decided and pending.get("approved") is True)
            trace("chat.approval_resolved", approval_id=approval_id, kind=kind, title=title, approved=approved,
                  timed_out=not decided, waited_seconds=round(time.monotonic() - asked_at, 3))
            approval_item["approved"] = approved
            approval_item["ok"] = approved
            emit({"type": "approval_resolved", "approval_id": approval_id, "approved": approved})
            return approved, approval_item

        worklog = []
        artifacts_by_path = {}
        finished = False
        disconnected = False
        temperature = {"thinking": 0.2, "expert": 0.15}[effort]
        max_tokens = 4096 if is_notebook_chat else {"thinking": 8192, "expert": 16384}[effort]
        use_thinking = False if is_notebook_chat else True
        reasoning_effort = "low" if is_notebook_chat else {"thinking": "medium", "expert": "high"}[effort]
        generation_seconds = 0.0
        thinking_seconds = 0.0
        generation_calls = 0
        usage_calls = 0
        provider_output_tokens = 0
        output_chars = 0
        provider_input_tokens = 0
        input_usage_calls = 0
        input_chars = 0
        usage_recorded = False
        model_rationale_chunks = []
        last_round_reasoning = {"text": ""}

        def log_step(text, ok=None, status="Working…", detail=None):
            trace("chat.step", text=str(text), ok=ok, status=status, detail=str(detail or ""))
            item = {"text": str(text), "ok": ok, "detail": str(detail or "")[:12000]}
            worklog.append(item)
            if len(worklog) > 120:
                del worklog[:-120]
            emit({"type": "phase", "text": item["text"], "ok": ok, "detail": item["detail"], "status": status})


        def describe_messages(items):
            rows = []
            for item in items:
                content = item.get("content") if isinstance(item, dict) else ""
                if isinstance(content, list):
                    content = "".join(str(part.get("text") or "") for part in content if isinstance(part, dict) and part.get("type") == "text")
                rows.append({"role": item.get("role") if isinstance(item, dict) else "?", "chars": len(str(content or ""))})
            return rows

        def last_message_text(items):
            content = items[-1].get("content") if items and isinstance(items[-1], dict) else ""
            if isinstance(content, list):
                content = "".join(str(part.get("text") or "") for part in content if isinstance(part, dict) and part.get("type") == "text")
            return str(content or "")

        def generate_response():
            nonlocal generation_seconds, generation_calls, usage_calls, thinking_seconds
            nonlocal provider_output_tokens, output_chars, active_candidate_index, model
            nonlocal provider_input_tokens, input_usage_calls, input_chars
            available = [index for index in range(len(route_candidates)) if index not in failed_candidate_indices]
            if active_candidate_index in available:
                available.remove(active_candidate_index)
                available.insert(0, active_candidate_index)
            last_error = None
            queue = list(available)
            empty_retries = {}
            while queue:
                candidate_index = queue.pop(0)
                candidate = route_candidates[candidate_index]
                retrying_empty = empty_retries.get(candidate_index, 0) > 0
                emit({"type": "draft_reset"})
                chunks = []
                file_tracker = FileStreamTracker()
                rationale_chunks = []
                lead = ""
                thinking_ended_at = None
                think_tail = ""
                usage_tokens_this_call = None
                input_tokens_this_call = None
                started_at = time.monotonic()
                generation_calls += 1
                stream = None
                try:
                    apply_route_candidate(candidate)
                    call_messages = messages
                    if retrying_empty:
                        call_messages = list(messages) + [{
                            "role": "system",
                            "content": "Your previous reply was empty. Reply now with visible text or one complete action block (@@@ RUN ... @@@ END). Do not answer with reasoning only.",
                        }]
                    for sent in call_messages:
                        sent_content = sent.get("content") if isinstance(sent, dict) else ""
                        if isinstance(sent_content, str):
                            input_chars += len(sent_content)
                        elif isinstance(sent_content, list):
                            input_chars += sum(len(str(part.get("text") or "")) for part in sent_content if isinstance(part, dict) and part.get("type") == "text")
                    trace("chat.model_request", model=model, entry=candidate.get("member_label") or candidate.get("model"),
                          attempt=generation_calls, retrying_empty=retrying_empty, think=False if retrying_empty else use_thinking,
                          temperature=temperature, max_tokens=max_tokens, reasoning_effort=reasoning_effort,
                          messages=describe_messages(call_messages), last_message=last_message_text(call_messages))
                    stream = K.stream_chat(
                        call_messages,
                        model=model,
                        think=False if retrying_empty else use_thinking,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        reasoning_effort=reasoning_effort,
                    )
                    in_think = False
                    pend = ""

                    def push_reasoning(text):
                        if not text:
                            return
                        piece = text if rationale_chunks else lead + text
                        rationale_chunks.append(piece)
                        emit({"type": "reasoning", "text": piece})

                    def push_answer(text):
                        nonlocal thinking_ended_at
                        if not text:
                            return
                        chunks.append(text)
                        emit({"type": "draft", "text": text})
                        for stream_event in file_tracker.feed(text):
                            emit(stream_event)
                        if thinking_ended_at is None and rationale_chunks and text.strip():
                            thinking_ended_at = time.monotonic()

                    def route_text(text, final=False):
                        """Split streamed content into reasoning (inside <think>) and answer text."""
                        nonlocal in_think, pend
                        pend = STRAY_TOOL_TAG_RE.sub("", pend + text)
                        while True:
                            tag = THINK_TAG_RE.search(pend)
                            if tag:
                                before = pend[:tag.start()]
                                closing = bool(tag.group(1))
                                if closing and not in_think:
                                    # Closing tag with no opener: everything so far was reasoning.
                                    earlier = "".join(chunks) + before
                                    chunks.clear()
                                    emit({"type": "draft_reset"})
                                    push_reasoning(earlier)
                                elif in_think:
                                    push_reasoning(before)
                                else:
                                    push_answer(before)
                                in_think = not closing
                                pend = pend[tag.end():]
                                continue
                            hold = ""
                            if not final:
                                cut = pend.rfind("<")
                                tail_len = len(pend) - cut
                                if cut != -1 and ">" not in pend[cut:] and (tail_len < 12 or (tail_len < 40 and re.fullmatch(r"</?[A-Za-z0-9_|:]*", pend[cut:]))):
                                    hold = pend[cut:]
                                    pend = pend[:cut]
                            (push_reasoning if in_think else push_answer)(pend)
                            pend = hold
                            break

                    for kind, chunk in stream:
                        if not chunk:
                            continue
                        kind_name = str(kind or "").strip().lower().replace("-", "_")
                        if kind_name in MODEL_RATIONALE_KINDS or kind_name in THINKING_KINDS:
                            if isinstance(chunk, str):
                                push_reasoning(chunk)
                            continue
                        if kind_name in ("usage", "stats", "metadata") and isinstance(chunk, dict):
                            usage = chunk.get("usage") if isinstance(chunk.get("usage"), dict) else chunk
                            token_value = next((usage.get(key) for key in ("completion_tokens", "output_tokens", "completionTokens", "outputTokens") if usage.get(key) is not None), None)
                            try:
                                if token_value is not None:
                                    usage_tokens_this_call = max(int(token_value), usage_tokens_this_call or 0)
                            except (TypeError, ValueError):
                                pass
                            prompt_value = next((usage.get(key) for key in ("prompt_tokens", "input_tokens", "promptTokens", "inputTokens", "prompt_eval_count") if usage.get(key) is not None), None)
                            try:
                                if prompt_value is not None:
                                    input_tokens_this_call = max(int(prompt_value), input_tokens_this_call or 0)
                            except (TypeError, ValueError):
                                pass
                            continue
                        if kind_name == "content":
                            route_text(chunk if isinstance(chunk, str) else str(chunk))
                    route_text("", final=True)
                    for stream_event in file_tracker.finish():
                        emit(stream_event)
                    raw_response = "".join(chunks).strip()
                    if not raw_response:
                        raise RuntimeError("The model returned no response text.")
                    active_candidate_index = candidate_index
                    last_round_reasoning["text"] = "".join(rationale_chunks).strip()
                    if rationale_chunks:
                        thinking_seconds += max(0.0, (thinking_ended_at or time.monotonic()) - started_at)
                        model_rationale_chunks.extend(rationale_chunks)
                    output_chars += sum(len(chunk) for chunk in chunks) + sum(len(chunk) for chunk in rationale_chunks)
                    trace("chat.model_response", model=model, entry=candidate.get("member_label") or candidate.get("model"),
                          seconds=round(time.monotonic() - started_at, 3), answer=raw_response,
                          reasoning="".join(rationale_chunks).strip(), output_tokens=usage_tokens_this_call,
                          input_tokens=input_tokens_this_call)
                    return raw_response
                except (BrokenPipeError, ConnectionResetError):
                    trace("chat.client_disconnected", during="model response", seconds=round(time.monotonic() - started_at, 3))
                    raise
                except Exception as exc:
                    last_error = exc
                    trace("chat.model_error", model=model, entry=candidate.get("member_label") or candidate.get("model"),
                          seconds=round(time.monotonic() - started_at, 3), partial_answer="".join(chunks),
                          partial_reasoning="".join(rationale_chunks), error=exc)
                    if rationale_chunks:
                        emit({"type": "reasoning_reset", "text": "".join(model_rationale_chunks).strip()})
                    if str(exc) == "The model returned no response text." and empty_retries.get(candidate_index, 0) < 2:
                        empty_retries[candidate_index] = empty_retries.get(candidate_index, 0) + 1
                        queue.insert(0, candidate_index)
                        log_step(
                            "The model returned an empty reply. Retrying once more…",
                            None,
                            status="Retrying…",
                            detail="Entry: {}".format(candidate.get("member_label") or candidate.get("model")),
                        )
                        continue
                    failed_candidate_indices.add(candidate_index)
                    remaining = [index for index in range(len(route_candidates)) if index not in failed_candidate_indices]
                    if not remaining:
                        raise RuntimeError("Every model/key entry in this group failed. Last error: " + str(exc)) from exc
                    next_candidate = route_candidates[remaining[0]]
                    log_step(
                        "This model or key did not complete the request. Switching to the next group entry…",
                        False,
                        status="Trying fallback…",
                        detail="Failed entry: {}\nReason: {}\nNext entry: {}".format(
                            candidate.get("member_label") or candidate.get("model"),
                            str(exc)[:1200],
                            next_candidate.get("member_label") or next_candidate.get("model"),
                        ),
                    )
                finally:
                    generation_seconds += max(0.0, time.monotonic() - started_at)
                    if usage_tokens_this_call is not None:
                        usage_calls += 1
                        provider_output_tokens += usage_tokens_this_call
                    if input_tokens_this_call is not None:
                        input_usage_calls += 1
                        provider_input_tokens += input_tokens_this_call
                    close = getattr(stream, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            pass
            raise RuntimeError("No working model/key entry was found." + (" " + str(last_error) if last_error else ""))

        def response_stats():
            seconds = max(generation_seconds, 0.0)
            has_exact_usage = generation_calls > 0 and usage_calls == generation_calls
            if has_exact_usage:
                token_count = provider_output_tokens
                estimated = False
            else:
                token_count = max(1, round(output_chars / 4)) if output_chars else 0
                estimated = True
            rate = token_count / seconds if seconds > 0 and token_count > 0 else 0.0
            if generation_calls > 0 and input_usage_calls == generation_calls:
                prompt_count = provider_input_tokens
                prompt_estimated = False
            else:
                prompt_count = round(input_chars / 4) if input_chars else 0
                prompt_estimated = True
            return {
                "thought_seconds": round(seconds, 1),
                "output_tokens": int(token_count),
                "input_tokens": int(prompt_count),
                "tokens_per_second": round(rate, 1),
                "tokens_estimated": estimated,
                "input_estimated": prompt_estimated,
            }

        def search_result_text(query, result):
            if not result.get("ok"):
                return "Web search for {!r} did not complete: {}".format(query, result.get("message", "unknown error"))
            lines = ["Web search results for: " + query]
            for index, item in enumerate(result.get("results", []), 1):
                lines.append("{}. {}\nURL: {}\nSnippet: {}".format(
                    index, item.get("title", "Untitled"), item.get("url", ""), item.get("snippet", "")
                ))
            return "\n\n".join(lines)

        try:
            final_raw = ""
            validation_errors = []
            max_rounds = 12
            file_action_retries = 0
            summary_requests = 0
            stall_nudges = 0
            work_recap = []
            notebook_changes = []
            notebook_tool_retries = 0
            for round_index in range(max_rounds):
                if round_index == 0 and DESKTOP_VISUAL_REQUEST_RE.search(user_text):
                    final_raw = (
                        "I can't capture or view your live desktop, screen, or GUI. I can read any file your current OS account is permitted to access. "
                        "Attach a screenshot to show me what is on screen. File changes and commands still follow your approval settings."
                    )
                    log_step("Explained the desktop access boundary.", True, status="Guidance ready…", detail="No live screen capture or unauthorized local access was attempted.")
                    break


                if round_index == 0 and SYSTEM_PROMPT_REQUEST_RE.fullmatch(user_text):
                    active_prompt = self.app.chat_system_prompt(chat_id, effort=effort)
                    for key_entry in K.PROVIDER_KEYS:
                        secret = str(key_entry.get("value") or "")
                        if len(secret) >= 8:
                            active_prompt = active_prompt.replace(secret, "[REDACTED API KEY]")
                    raw = (
                        "The exact Kurt-controlled system prompt for this chat is displayed in the expanded, read-only prompt card below. "
                        "Provider-owned internal instructions are not available to Kurt."
                    )
                    artifacts_by_path["Active Kurt system prompt"] = {
                        "path": "Active Kurt system prompt",
                        "kind": "system_prompt",
                        "content": active_prompt,
                        "preview_only": True,
                        "validation": {"ok": True, "checked": True, "message": "Active prompt · read-only preview"},
                    }
                    log_step(
                        "Retrieved the exact active Kurt system prompt.", True,
                        status="Prompt ready…",
                        detail="The prompt below is the first system message assembled by Kurt for this chat, including the effort rules. API-key values are redacted. Conversation history and attached-file context are separate messages and are not included.",
                    )
                    final_raw = raw
                    break
                raw = generate_response()
                if raw:
                    raw = ALT_ACTION_OPENER_RE.sub("\n@@@ ", raw)
                    raw = normalize_file_action_blocks(raw)
                    noted = notebook.apply_actions(chat, split_thinking(raw)[1])
                    if noted:
                        for ok, message in noted:
                            log_step(message, ok, status="Updating notebook…")
                            notebook_changes.append(message)
                        raw = notebook.remove_actions(raw)
                        self.app.save_chats()
                        if not re.search(r"\w", split_thinking(raw)[1]):
                            raw += "\nHere is what happened in your notebook:"
                if not raw:
                    final_raw = "Kurt did not return any response text. Check the selected model and provider configuration."
                    break

                # Keep rationale in the same Activity list at the time it was produced.
                round_rationale = "\n\n".join(part for part in (last_round_reasoning["text"], split_thinking(raw)[0].strip(), pre_action_narration(raw)) if part).strip()
                if round_rationale:
                    worklog.append({"kind": "thinking", "text": "Thinking", "ok": None, "detail": round_rationale[:12000]})

                tool_actions = []
                for match in RUN_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "RUN", action_argument(match, keep_newlines=True)))
                for match in SEARCH_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "SEARCH", action_argument(match)))
                for match in READ_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "READ", action_argument(match)))
                for match in LIST_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "LIST", action_argument(match)))
                for match in DELETE_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "DELETE", action_argument(match)))
                for match in AGENT_RUN_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "AGENT_RUN", action_argument(match, keep_newlines=True)))
                for match in AGENT_READ_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "AGENT_READ", action_argument(match)))
                for match in AGENT_LIST_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "AGENT_LIST", action_argument(match)))
                for match in SUBAGENT_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "SUBAGENT", (match.group(1).strip(), match.group(2).strip())))
                for match in K.BLOCK_RE.finditer(raw):
                    kind, target, body = match.group(1), match.group(2), match.group(3)
                    if kind in ("WRITE", "EDIT"):
                        tool_actions.append((match.start(), kind, (target.strip(), body)))
                for match in AGENT_WRITE_ACTION_RE.finditer(raw):
                    tool_actions.append((match.start(), "AGENT_WRITE", (match.group(1).strip(), match.group(2))))
                tool_actions.sort(key=lambda item: item[0])

                if tool_actions and notebook.is_notebook(chat):
                    skipped_actions = ", ".join(sorted({action for _position, action, _argument in tool_actions}))
                    log_step("Skipped a file, command or web request: a notebook only keeps notes.", None, status="Replying…",
                             detail="Notebook chats have no tools. Skipped: " + skipped_actions + ".")
                    attempted_raw = raw
                    tool_actions = []
                    raw = NOTEBOOK_BLOCKED_ACTION_RE.sub("", raw).strip()
                    if not notebook_changes and notebook_tool_retries < 2 and round_index < max_rounds - 1:
                        notebook_tool_retries += 1
                        messages.append({"role": "assistant", "content": attempted_raw})
                        messages.append({"role": "user", "content": NOTEBOOK_TOOLS_RETRY_MESSAGE})
                        continue

                if tool_actions:
                    if round_index >= max_rounds - 1:
                        validation_errors.append("Kurt reached the maximum of {} tool rounds.".format(max_rounds))
                    else:
                        results = []
                        subagent_actions = [(position, argument[0].strip()[:48] or "Subagent", argument[1].strip())
                                            for position, action, argument in tool_actions if action == "SUBAGENT"]
                        if subagent_actions:
                            subagent_actions = subagent_actions[:3]
                            agent_records = [{"id": uuid.uuid4().hex[:8], "name": name, "task": task, "status": "Running"}
                                             for _position, name, task in subagent_actions]
                            emit({"type": "agents", "agents": agent_records, "running": len(agent_records)})
                            log_step("Lead agent delegated {} task(s) to subagents.".format(len(agent_records)), None,
                                     status="{} subagent(s) running…".format(len(agent_records)),
                                     detail="Delegation decision recorded. Each child has its own private context and receives only its assigned task brief, not this chat; children cannot access local files, execute commands, or approve changes.")
                            for record in agent_records:
                                log_step("Subagent {} started: {}".format(record["name"], record["task"][:220]), None,
                                         status="{} subagent(s) running…".format(len(agent_records)),
                                         detail="Assigned task: " + record["task"][:4000])
                            def run_child(task_text):
                                child_system = ("You are a read-only analysis subagent with your own private context. You cannot see the lead's conversation, only the task brief below. "
                                                "Do not access files, request tools, run commands, or propose mutations. If the brief lacks something you need, say so instead of guessing. "
                                                "Return concise findings and uncertainties to the lead agent.")
                                child_messages = [{"role": "system", "content": child_system},
                                                  {"role": "user", "content": "Task brief from the lead:\n" + task_text}]
                                child_chunks = []
                                for child_kind, child_chunk in K.stream_chat(child_messages, model=model, think=False,
                                                                              temperature=0.2, max_tokens=3072,
                                                                              reasoning_effort="medium"):
                                    if child_kind == "content" and isinstance(child_chunk, str):
                                        child_chunks.append(child_chunk)
                                return "".join(child_chunks).strip()[:12000] or "No findings returned."
                            completed_children = []
                            with concurrent.futures.ThreadPoolExecutor(max_workers=len(agent_records),
                                                                        thread_name_prefix="kurt-subagent") as pool:
                                future_map = {pool.submit(run_child, task): (index, record)
                                              for index, ((_position, _name, task), record) in enumerate(zip(subagent_actions, agent_records))}
                                while future_map:
                                    completed, _pending = concurrent.futures.wait(
                                        tuple(future_map), timeout=0.25,
                                        return_when=concurrent.futures.FIRST_COMPLETED)
                                    for future in completed:
                                        index, record = future_map.pop(future)
                                        try:
                                            finding, child_ok = future.result(), True
                                        except Exception as exc:
                                            finding, child_ok = "Subagent failed: " + str(exc), False
                                        completed_children.append((index, record["name"], finding))
                                        running_count = len(future_map)
                                        log_step("Subagent {} {}.".format(record["name"], "completed" if child_ok else "failed"),
                                                 child_ok, status="{} subagent(s) running…".format(running_count), detail=finding)
                                        emit({"type": "agent_event", "id": record["id"], "name": record["name"],
                                              "status": "Completed" if child_ok else "Failed", "detail": finding,
                                              "running": running_count})
                            completed_children.sort(key=lambda item: item[0])
                            results.append("[Subagent findings for the lead agent]\n" + "\n\n".join(
                                "### {}\n{}".format(name, finding) for _index, name, finding in completed_children))
                        for _position, action, argument in tool_actions:
                            if action == "SUBAGENT":
                                continue
                            if action in ("RUN", "AGENT_RUN"):
                                if not argument:
                                    results.append("[Command rejected] The command action did not include a command.")
                                else:
                                    try: self.app.prewarm_chat_environment(chat_id, with_pip=self.app._command_needs_pip(argument))
                                    except Exception: pass
                                    auto_run = bool(AUTO_RUN_READONLY and self.app.is_readonly_command(chat_id, argument))
                                    if auto_run:
                                        approved, approval_item = True, {"approval": {"id": ""}}
                                    else:
                                        approved, approval_item = wait_for_user_approval("command", "Run terminal command", command=argument,
                                            detail="This exact command will run with your account's permissions, starting in the session's " + ("linked folder" if chat.get("linked_folder") else "private workspace") + ".")
                                    if not approved:
                                        results.append("[Command declined] The user declined this command. It was not executed: " + argument)
                                    else:
                                        linked = str(chat.get("linked_folder") or "").strip()
                                        terminal_id = uuid.uuid4().hex[:12]
                                        try:
                                            before_outputs = self.app._snapshot_outputs(self.app.chat_work_root(chat_id))
                                        except Exception:
                                            before_outputs = {}
                                        emit({"type": "terminal_start", "id": terminal_id, "command": argument})
                                        def stream_terminal(chunk, reset=False):
                                            emit({"type": "terminal_chunk", "id": terminal_id, "text": str(chunk or ""), "reset": bool(reset)})
                                        try:
                                            command_result = self.app.run_command(chat_id, argument, on_output=stream_terminal)
                                        except Exception as exc:
                                            command_result = {"ok": False, "returncode": -1, "output": str(exc), "elapsed": None}
                                            stream_terminal(str(exc) + "\n")
                                        exit_code = command_result.get("returncode", -1)
                                        command_ok = bool(command_result.get("ok"))
                                        output_text = str(command_result.get("output") or "(No terminal output.)")
                                        duration = command_result.get("elapsed")
                                        emit({"type": "terminal_done", "id": terminal_id, "returncode": exit_code,
                                              "ok": command_ok, "elapsed": duration})
                                        try:
                                            for generated in self.app.collect_user_outputs(chat_id, before_outputs):
                                                artifacts_by_path[generated["path"]] = generated
                                                emit({"type": "artifact", "artifact": generated})
                                        except Exception as output_error:
                                            trace("chat.generated_output_scan_failed", error=output_error)
                                        approval_item["output"] = {"text": output_text, "returncode": exit_code, "ok": command_ok, "elapsed": duration}
                                        if auto_run:
                                            log_step("Ran read-only command: " + argument[:160], command_ok, status="Inspecting workspace…", detail="Exit code {}\n{}".format(exit_code, output_text))
                                        else:
                                            emit({"type": "approval_output", "approval_id": approval_item["approval"]["id"], "output": approval_item["output"]})
                                        if not auto_run:
                                            work_recap.append(("command", argument, command_ok, exit_code))
                                        results.append("[Actual terminal result]\nCommand: {}\nExit code: {}\nStatus: {}\nDuration: {}\nOutput:\n{}\nUse this actual result; do not claim success when the exit code is non-zero.".format(
                                            argument, exit_code, "succeeded" if command_ok else "failed", (str(duration)+"s" if duration is not None else "not reported"), output_text))
                            elif action == "DELETE":
                                target_path = str(argument or "").strip()
                                if len(target_path) >= 2 and target_path[0] in "\"'" and target_path[-1] == target_path[0]:
                                    target_path = target_path[1:-1].strip()
                                if not target_path:
                                    results.append("[File deletion rejected] The DELETE action did not include a file path.")
                                else:
                                    try:
                                        reviewed = self.app.prepare_file_deletion(chat_id, target_path)
                                    except Exception as exc:
                                        log_step("File deletion proposal rejected: " + target_path, False,
                                                 status="Could not prepare deletion…", detail=str(exc))
                                        results.append("[File deletion rejected] {}: {}".format(target_path, exc))
                                    else:
                                        approved, approval_item = wait_for_user_approval(
                                            "delete_file", "Delete local file", path=reviewed["path"],
                                            artifact_path=reviewed["path"],
                                            detail=("Permanently delete this one regular file?\n\n{}\n\nSize: {}\nNo directories or other files will be removed.".format(
                                                reviewed["path"], K.fmt_bytes(reviewed["size"]))))
                                        if not approved:
                                            results.append("[File deletion declined] The file was not deleted: " + reviewed["path"])
                                        else:
                                            try:
                                                deleted = self.app.delete_approved_file(
                                                    chat_id, reviewed["path"], reviewed["sha256"], reviewed["linked_root"],
                                                    reviewed["device"], reviewed["inode"])
                                                approval_item["output"] = {"text": deleted["message"], "returncode": 0, "ok": True, "elapsed": 0}
                                                emit({"type": "approval_output", "approval_id": approval_item["approval"]["id"], "output": approval_item["output"]})
                                                log_step("Deleted approved file: " + deleted["path"], True,
                                                         status="File deleted…", detail=deleted["message"])
                                                work_recap.append(("delete", deleted["path"]))
                                                results.append("[File deletion succeeded] " + deleted["path"])
                                            except Exception as exc:
                                                approval_item["output"] = {"text": str(exc), "returncode": 1, "ok": False, "elapsed": 0}
                                                emit({"type": "approval_output", "approval_id": approval_item["approval"]["id"], "output": approval_item["output"]})
                                                log_step("Approved file deletion failed: " + reviewed["path"], False,
                                                         status="File deletion failed…", detail=str(exc))
                                                results.append("[File deletion failed] {}: {}".format(reviewed["path"], exc))
                            elif action in ("WRITE", "EDIT", "AGENT_WRITE"):
                                target, body = argument
                                one_action_answer = "@@@ {} {}\n{}\n@@@ END".format(action, target, body)
                                proposed, proposal_errors = self.app.artifacts_from_answer(one_action_answer, chat_id)
                                if proposal_errors or not proposed:
                                    message = "; ".join(proposal_errors) if proposal_errors else "No valid file proposal was produced."
                                    log_step("File proposal rejected: " + target, False, status="Could not prepare file…", detail=message)
                                    if re.search(r"(?i)path is required|outside this session", message):
                                        message += " Use exactly: @@@ WRITE <relative/path.ext> on ONE line, then the complete file contents, then @@@ END on its own line."
                                    results.append("[File proposal rejected] {}: {}".format(target, message))
                                else:
                                    artifact = proposed[0]
                                    validation = artifact.get("validation") or {}
                                    if not validation.get("ok", False):
                                        results.append("[File proposal rejected] {}: validation failed.".format(target))
                                    else:
                                        artifacts_by_path[artifact["path"]] = artifact
                                        emit({"type":"artifact","artifact":artifact})
                                        approved, _approval_item = wait_for_user_approval("file", "Save file change", path=artifact["target_path"],
                                            artifact_path=artifact.get("target_path") or artifact["path"], detail=("Create " if not artifact.get("exists") else "Replace ") + artifact["target_path"] + "? Review the full file in the right-hand preview pane.")
                                        if approved:
                                            try:
                                                saved = self.app.apply_approved_file(chat_id, artifact["target_path"], artifact["content"],
                                                    artifact.get("expected_sha256"), artifact.get("linked_root", ""))
                                                artifact["workspace_written"] = True
                                                artifact["approval_required"] = False
                                                artifact["validation"]["message"] = "Saved with approval"
                                                log_step("Saved approved file: " + artifact["target_path"], True, status="File saved…", detail=saved.get("message", "File write completed."))
                                                work_recap.append(("file", saved.get("path") or artifact["target_path"], "Replaced" if artifact.get("exists") else "Created"))
                                                results.append("[File write succeeded] {}".format(saved.get("path")))
                                            except Exception as exc:
                                                artifact["validation"]={"ok":False,"checked":True,"message":"Write failed: "+str(exc)}
                                                log_step("Approved file write failed: " + artifact["target_path"], False, status="File write failed…", detail=str(exc))
                                                results.append("[File write failed] {}: {}".format(target, exc))
                                        else:
                                            artifact["validation"]["message"] = "Declined · not saved"
                                            results.append("[File write declined] The file was not saved: " + artifact["target_path"])
                                        emit({"type":"artifact_update","artifact":artifact})
                            elif action in ("READ", "AGENT_READ"):
                                if not argument:
                                    results.append("[Read rejected] A file path is required.")
                                else:
                                    try:
                                        path = self.app.resolve_user_read_path(chat_id, argument)
                                        content = self.app.read_agent_file(str(path))
                                        log_step("Read local file: " + str(path), True, status="Reading local file…",
                                                 detail="Read-only access using the current OS account's existing permissions; no file was changed.")
                                        results.append("[Local file read]\nPath: {}\n\n{}".format(
                                        self.app.display_chat_path(chat_id, path), content))
                                    except Exception as exc:
                                        log_step("Local file read failed: " + argument, False, status="Could not read local file…", detail=str(exc))
                                        results.append("[Local file read failed]\nPath: {}\nReason: {}".format(argument, exc))
                            elif action in ("LIST", "AGENT_LIST"):
                                try:
                                    path = self.app.resolve_user_read_path(chat_id, argument or ".")
                                    path, entries = self.app.list_agent_directory(str(path))
                                    parent = self.app.display_chat_path(chat_id, path)
                                    lines = ["[Local directory listing]\nParent: " + parent]
                                    for item in entries[:80]:
                                        label = "[DIR] " if item["directory"] else "[LINK] " if item.get("symlink") else "[FILE] "
                                        lines.append(label + "./" + item["name"] + (" ({})".format(K.fmt_bytes(item["size"])) if item["size"] else ""))
                                    if len(entries) > 80:
                                        lines.append("… {} more entries not shown".format(len(entries) - 80))
                                    log_step("Listed local directory: " + str(path), True, status="Browsing local files…",
                                             detail="Read-only listing with the current OS account's existing permissions. Symbolic links are shown but not followed.")
                                    results.append("\n".join(lines))
                                except Exception as exc:
                                    log_step("Local directory listing failed: " + (argument or "."), False, status="Could not list local directory…", detail=str(exc))
                                    results.append("[Local directory listing failed]\nPath: {}\nReason: {}".format(argument, exc))
                            else:
                                log_step("Searching the web: " + argument, status="Searching the web…", detail="Search query: " + argument)
                                result = self.app.search_web(argument)
                                search_details = search_result_text(argument, result)
                                log_step(result.get("message", "Web search completed."), result.get("ok"), status="Reviewing sources…", detail=search_details[:10000])
                                results.append("[Web search result]\n" + search_details)
                        messages.append({"role": "assistant", "content": raw})
                        messages.append({
                            "role": "user",
                            "content": "\n\n".join(results) + "\n\nUse these actual results. Continue the task; do not repeat completed actions." + (
                                "\nWeb search failed. Do not retry it more than once more. If it keeps failing, answer in plain text from your own knowledge and say clearly that it could not be verified online."
                                if any("did not complete" in str(item) for item in results) else ""),
                        })
                        continue

                retry_reason = file_action_retry_reason(raw, tool_actions) if not tool_actions and not notebook_changes and not notebook.is_notebook(chat) else ""
                if retry_reason and file_action_retries < 2 and round_index < max_rounds - 1:
                    file_action_retries += 1
                    log_step("The model described a file change but did not emit a usable WRITE block. Asking it to emit the block.", False, status="Retrying…",
                             detail="Reason: " + retry_reason + ". The application is asking the model to repeat the Change summary together with the complete action block.")
                    messages.append({"role": "assistant", "content": raw})
                    messages.append({"role": "user", "content": FILE_ACTION_RETRY_MESSAGE.format(reason=retry_reason)})
                    continue

                if not tool_actions and not re.search(ACTION_MARKER_RE + r"\s*(?:WRITE|EDIT|DELETE|SYSTEM_PROMPT|AGENT_WRITE)\b", raw, re.I):
                    _rationale_probe, reply_probe = split_thinking(raw)
                    reply_probe = K.BLOCK_RE.sub("", strip_unsupported_actions(reply_probe)).strip()
                    if not re.search(r"\w", reply_probe) and round_index < max_rounds - 1:
                        log_step(
                            "The model produced no visible answer. Asking it to answer in plain text.",
                            False,
                            status="Retrying…",
                            detail="The reply contained only reasoning, an unsupported or incomplete tool call, or an unterminated action block, so there was nothing to show. The application is asking the model again instead of finishing with an empty reply.",
                        )
                        messages.append({"role": "assistant", "content": raw})
                        messages.append({
                            "role": "user",
                            "content": "Your previous reply had no visible answer: it contained only reasoning, an unsupported tool call, or an incomplete action block. Answer the user's last question directly in plain text now. If you need current information, use exactly one complete block: @@@ SEARCH, the query on the next line, then @@@ END. Do not use any other tool-call format.",
                        })
                        continue

                first_edit = re.search(ACTION_MARKER_RE + r"\s*(?:WRITE|EDIT|DELETE|SYSTEM_PROMPT|AGENT_WRITE)\b", raw, re.I)
                if first_edit:
                    preamble = raw[:first_edit.start()]
                    if preamble.strip():
                        log_step("Reviewed Kurt’s proposed Change summary.", True, status="Reviewing changes…", detail=preamble.strip()[:10000])
                    has_summary = re.search(r"(?i)change\s+summary|planned\s+changes|changes\s+to\s+make", preamble)
                    if not has_summary and round_index < max_rounds - 1:
                        log_step("Requesting the required file-by-file change summary before accepting edits.", False, status="Preparing change summary…", detail="Kurt proposed file actions without first explaining each file and its intended changes. The application has not accepted or written those changes; it is asking Kurt to provide the required summary and repeat the complete action blocks.")
                        messages.append({"role": "assistant", "content": raw})
                        messages.append({
                            "role": "user",
                            "content": "Your response contains WRITE/EDIT actions but no clear file-by-file Change summary before them. Provide a detailed Change summary describing exactly what each file will change and why, then reproduce the complete action blocks. Do not omit or shorten file contents.",
                        })
                        continue
                    if not has_summary:
                        validation_errors.append("File changes were withheld because Kurt did not provide the required change summary.")
                        final_raw = "Kurt proposed file changes but did not provide the required file-by-file Change summary. No files from that response were accepted."
                        break

                new_artifacts, validation_errors = self.app.artifacts_from_answer(raw, chat_id)
                # WRITE/EDIT/AGENT_WRITE are handled in-order in the action loop above.
                new_artifacts = [item for item in new_artifacts if item.get("kind") == "system_prompt"]


                for artifact in new_artifacts:
                    artifacts_by_path[artifact["path"]] = artifact
                    validation = artifact.get("validation") or {}
                    if artifact.get("kind") == "system_prompt":
                        log_step("Prepared a Kurt system-prompt proposal for review; it has not been saved.", True, status="Ready for review…", detail="The full replacement prompt is displayed in a review card. It will only become active after the user explicitly selects Apply prompt to Kurt.")
                    elif validation.get("checked"):
                        log_step("Syntax validation passed: " + artifact["path"], True, status="Preparing response…", detail=validation.get("message", "The file passed the configured syntax checks."))
                    else:
                        log_step("Basic file validation passed: " + artifact["path"], True, status="Preparing response…", detail=validation.get("message", "No language-specific compiler was available; basic parsing/structure checks completed where supported."))
                if validation_errors:
                    for error in validation_errors:
                        target = error.split(":", 1)[0].strip()
                        artifacts_by_path.pop(target, None)
                if validation_errors and round_index < max_rounds - 1:
                    details = "\n".join("- " + item for item in validation_errors)
                    log_step("A generated file did not pass validation. Asking Kurt to repair it.", False, status="Repairing files…", detail=details[:10000])
                    messages.append({"role": "assistant", "content": raw})
                    messages.append({
                        "role": "user",
                        "content": "The application rejected these file changes during syntax/structure validation:\n" + details + "\nFix the reported problems, provide a concise Change summary, and return complete corrected file actions. Do not claim checks passed unless they do.",
                    })
                    continue
                if not tool_actions and not notebook_changes and not notebook.is_notebook(chat) and stall_nudges < 3 and round_index < max_rounds - 1:
                    stall_probe = K.BLOCK_RE.sub("", strip_unsupported_actions(split_thinking(raw)[1])).strip()
                    last_failed = bool(work_recap) and work_recap[-1][0] == "command" and not work_recap[-1][2]
                    promises = re.search(r"(?i)\b(let me|i(?:'|’)ll|i will|i(?:'|’)m going to|next,? i|now i|going to)\b", stall_probe)
                    if len(stall_probe) < 600 and promises and (last_failed or not work_recap):
                        stall_nudges += 1
                        log_step("The reply promised another step but contained no action. Asking Kurt to continue.", False, status="Continuing…",
                                 detail="The application detected a reply that stopped after saying what it would do next. It is asking the model to emit the action block or finish the task.")
                        messages.append({"role": "assistant", "content": raw})
                        messages.append({"role": "user", "content": STALL_NUDGE_MESSAGE})
                        continue
                if work_recap and summary_requests < 1 and round_index < max_rounds - 1:
                    thin_probe = K.BLOCK_RE.sub("", strip_unsupported_actions(split_thinking(raw)[1])).strip()
                    if len(re.sub(r"\s+", " ", thin_probe)) < 220:
                        summary_requests += 1
                        log_step("The final reply was too brief. Asking the model for a summary of what was done.", False, status="Writing summary…",
                                 detail="Files were changed or commands were run, but the visible reply did not summarize the work. The application is asking the model to write that summary as visible text.")
                        messages.append({"role": "assistant", "content": raw})
                        messages.append({"role": "user", "content": COMPLETION_SUMMARY_MESSAGE})
                        continue
                final_raw = raw
                break

            if validation_errors:
                for error in validation_errors:
                    log_step("Validation warning: " + error, False, status="Finishing with warnings…", detail="This artifact did not pass the configured check and is withheld from the accepted artifact list.")

            stats = response_stats()
            _unused, reply = split_thinking(final_raw)
            response_rationale = "\n\n".join(str(item.get("detail") or "") for item in worklog if isinstance(item, dict) and item.get("kind") == "thinking").strip()
            reply = strip_unsupported_actions(reply)
            reply = re.sub(r"\n{3,}", "\n\n", reply).strip()
            if work_recap and len(re.sub(r"\s+", " ", K.BLOCK_RE.sub("", reply)).strip()) < 220:
                reply = (reply + "\n\n" + build_work_recap(work_recap)).strip()
            if validation_errors:
                warning = "\n\n**Validation warning:** " + "; ".join(validation_errors)
                reply = (reply + warning).strip()
            visible = K.BLOCK_RE.sub("", reply).strip()
            visible, code_artifacts = extract_long_code_artifacts(visible)
            for artifact in code_artifacts:
                original_name = artifact["path"]
                stem, suffix = os.path.splitext(original_name)
                candidate = original_name
                duplicate = 2
                while candidate.casefold() in {str(name).casefold() for name in artifacts_by_path}:
                    candidate = "{}-{}{}".format(stem or "code-block", duplicate, suffix)
                    duplicate += 1
                artifact["path"] = candidate
                artifacts_by_path[candidate] = artifact
            artifacts = list(artifacts_by_path.values())
            if notebook_changes:
                visible = (visible + "\n\n" + "\n".join("- 📓 " + item for item in dict.fromkeys(notebook_changes))).strip()
            if (visible or artifacts) and chat.get("title") in (None, "", "New conversation"):
                chat["title"] = self.app.generate_chat_title(user_text, visible, model)
            if (not visible or not re.search(r"\w", visible)) and not artifacts:
                visible = EMPTY_REPLY_PLACEHOLDER_PREFIX + " or validated file artifact. Check the work log for tool and validation results."
            if visible or artifacts:
                record = {
                    "role": "assistant", "content": visible, "artifacts": artifacts,
                    "worklog": worklog, "reasoning": response_rationale,
                    "thinking_seconds": round(thinking_seconds, 1),
                    "effort": effort, "route": route_info["route"],
                    "model": model, "stats": stats, "ts": round(time.time(), 3),
                }
                chat["messages"].append(record)
                chat["updated"] = time.time()
                chat["model"] = model
                chat["effort"] = effort
                self.app.save_chats()
            trace("chat.assistant_message", content=visible, artifacts=[{"path": item.get("path"), "chars": len(str(item.get("content") or ""))} for item in artifacts_by_path.values()],
                  saved=bool(visible or artifacts), model=model, route=route_info["route"], stats=stats,
                  thinking_seconds=round(thinking_seconds, 1), worklog_steps=len(worklog), validation_errors=validation_errors)

            finished = True
            emit({
                "type": "done", "content": visible, "artifacts": artifacts,
                "worklog": worklog, "reasoning": response_rationale,
                "thinking_seconds": round(thinking_seconds, 1),
                "chat_id": chat_id, "title": chat["title"], "route": route_info["route"],
                "model": model, "effort": effort, "stats": stats,
            })
        except (BrokenPipeError, ConnectionResetError):
            disconnected = True
            trace("chat.client_disconnected", during="request")
            return
        except Exception as exc:
            trace("chat.error", message=str(exc), error=exc, worklog=worklog[-20:])
            try:
                emit({"type": "error", "message": str(exc)})
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
        finally:
            if generation_calls > 0 and not usage_recorded:
                usage_recorded = True
                try:
                    usage_stats = response_stats()
                    self.app.record_usage(
                        chat_id, model, route_info.get("route"),
                        usage_stats["input_tokens"], usage_stats["output_tokens"],
                        usage_stats["tokens_estimated"] or usage_stats["input_estimated"],
                        usage_stats["thought_seconds"],
                    )
                except Exception:
                    pass
            K.PROVIDER_KEYS[:] = original_provider_keys
            self.app.model_lock.release()
            if not disconnected:
                try:
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass