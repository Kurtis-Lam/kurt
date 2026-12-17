"""Handler methods for MCP media, model deletion, settings, file writes and Agent-mode messages."""

import kurt_web as _web_core
globals().update({name: value for name, value in vars(_web_core).items() if not name.startswith("__")})

class KurtHandlerSettingsAndFileWrites:
    def _serve_mcp_media(self, parsed):
        if not self._host_ok():
            self.send_error(403)
            return
        args = parse_qs(parsed.query)
        supplied = str(args.get("token", [""])[0])
        if not hmac.compare_digest(supplied, self.app.token):
            self.send_error(403)
            return
        path_value = str(args.get("path", [""])[0])
        expiry = self.app.mcp_media_allowlist.get(path_value, 0)
        if expiry < time.time():
            self.send_error(404)
            return
        try:
            path = Path(path_value)
            if path.is_symlink() or not path.is_file():
                self.send_error(404)
                return
            size = path.stat().st_size
            if size > 200 * 1024 * 1024:
                self.send_error(413)
                return
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if not (mime.startswith("image/") or mime.startswith("video/")):
                self.send_error(415)
                return
            start, end, status = 0, max(0, size - 1), 200
            range_header = self.headers.get("Range", "")
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip()) if range_header else None
            if match and size:
                start = int(match.group(1) or 0)
                end = int(match.group(2) or size - 1)
                if start >= size or end < start:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */{}".format(size))
                    self.end_headers()
                    return
                end = min(end, size - 1)
                status = 206
            length = max(0, end - start + 1) if size else 0
            with path.open("rb") as source:
                source.seek(start)
                payload = source.read(length)
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if status == 206:
                self.send_header("Content-Range", "bytes {}-{}/{}".format(start, end, size))
            self.end_headers()
            self.wfile.write(payload)
        except (OSError, ValueError):
            self.send_error(404)

    def _mcp_call(self, data):
        server = self.app.find_mcp_server(data.get("server_id"))
        if not server or not server.get("enabled", True):
            raise ValueError("That MCP server is not connected or enabled. Check Settings → MCP servers.")
        tool_name = str(data.get("tool_name") or "")
        tool = next((item for item in server.get("tools", []) if str(item.get("name")) == tool_name), None)
        if not tool:
            raise ValueError("That MCP tool is no longer available. Refresh the server's tools in Settings.")
        arguments = data.get("arguments") if isinstance(data.get("arguments"), dict) else {}
        if len(json.dumps(arguments, ensure_ascii=False)) > 100000:
            raise ValueError("MCP tool arguments are too large.")
        chat_id = str(data.get("chat_id") or "")
        chat = self.app.get_chat(chat_id)
        if not chat:
            raise ValueError("Conversation not found.")
        raw = call_mcp_tool(server, tool_name, arguments, timeout=600)
        normalized = self.app.normalize_mcp_result(raw)
        record = {"role": "assistant", "content": normalized["content"], "media": normalized["media"],
                  "mcp_tool": {"server": server.get("name"), "name": tool_name}}
        with self.app.lock:
            chat.setdefault("messages", []).append(record)
            if chat.get("title") in (None, "New conversation"):
                chat["title"] = "MCP · {}".format(tool_name.replace("_", " "))[:58]
            chat["updated"] = time.time()
            self.app.save_chats()
        self._json({"ok": True, "content": normalized["content"], "media": normalized["media"],
                    "server": server.get("name"), "tool_name": tool_name})

    def _delete_model(self, data):
        model_ref = str(data.get("model_ref") or "").strip()
        if not model_ref:
            raise ValueError("Choose a model to delete.")
        with self.app.model_lock:
            models = self.app.list_models()
            model = next((item for item in models if item.get("ref") == model_ref), None)
            if model is None:
                raise ValueError("That model is no longer installed or configured.")
            removed_group_ids = set()
            if model.get("type") == "local":
                if not K.ollama_up():
                    raise ValueError("Ollama is not running. Start Ollama before uninstalling a local model.")
                K.http_json("/api/delete", {"model": model.get("name") or model_ref}, timeout=60, method="DELETE")
                self.app.invalidate_installed_models()
                api_groups = self.app.settings.get("api_groups", [])
                kept_groups = []
                for group in api_groups:
                    if group.get("source") == "local" and str(group.get("local_model") or "") == model_ref:
                        removed_group_ids.add(str(group.get("id") or ""))
                        continue
                    if group.get("source") == "failover":
                        group["members"] = [member for member in group.get("members", []) if str(member.get("model") or "") != model_ref]
                        if not group["members"]:
                            removed_group_ids.add(str(group.get("id") or ""))
                            continue
                    kept_groups.append(group)
                self.app.settings["api_groups"] = kept_groups
            else:
                remote = next((item for item in K.REMOTE_MODELS if K.remote_model_ref(item) == model_ref), None)
                if remote is None:
                    raise ValueError("That API model is no longer configured.")
                remote_id = str(remote.get("id") or "")
                K.REMOTE_MODELS[:] = [item for item in K.REMOTE_MODELS if str(item.get("id") or "") != remote_id]
                kept_groups = []
                for group in self.app.settings.get("api_groups", []):
                    if group.get("source") == "api" and str(group.get("remote_id") or "") == remote_id:
                        removed_group_ids.add(str(group.get("id") or ""))
                        continue
                    if group.get("source") == "failover":
                        group["members"] = [member for member in group.get("members", []) if str(member.get("model") or "") != model_ref]
                        if not group["members"]:
                            removed_group_ids.add(str(group.get("id") or ""))
                            continue
                    kept_groups.append(group)
                self.app.settings["api_groups"] = kept_groups

            default_route = str(self.app.settings.get("default_route") or "")
            direct_prefixes = ("model|" + model_ref, "keymodel|" + model_ref + "|")
            if any(default_route == prefix or default_route.startswith(prefix) for prefix in direct_prefixes):
                self.app.settings["default_route"] = ""
            elif default_route.startswith(("group|", "pool|")):
                group_id = default_route.split("|", 1)[1]
                if group_id in removed_group_ids:
                    self.app.settings["default_route"] = ""

            if model_ref == K.MODEL or (model.get("type") == "local" and K.same_model(K.MODEL, model_ref)):
                alternatives = [item for item in self.app.list_models() if item.get("ref") != model_ref]
                if alternatives:
                    K.MODEL = K.SAVED_MODEL = alternatives[0]["ref"]
                else:
                    K.MODEL = K.SAVED_MODEL = K.DEFAULT_MODEL
            self.app.settings["model"] = K.MODEL
            K.save_config()
            self.app.save_settings()
        self._json({"ok": True, "model_ref": model_ref, "model": K.MODEL})

    def _settings(self, data):
        with self.app.model_lock:
            self._settings_locked(data)

    def _settings_locked(self, data):
        if "model" in data and not data.get("api_group_action"):
            self.app.set_model(str(data.get("model") or ""))
        if "default_route" in data:
            route_info = self.app.resolve_chat_route(data.get("default_route"))
            self.app.set_model(route_info["model"])
            self.app.settings["default_route"] = route_info["route"]
        if "project_root" in data:
            root = Path(str(data.get("project_root") or "")).expanduser().resolve()
            if not root.exists() or not root.is_dir():
                raise ValueError("Choose an existing directory for the default workspace.")
            home = Path.home().expanduser().resolve()
            if root == Path(root.anchor) or root == home or root in home.parents:
                raise ValueError("Choose a specific project folder, not your home folder or the computer's system root.")
            self.app.settings["project_root"] = str(root)
        if "system_prompt" in data:
            if data.get("prompt_proposal"):
                chat = self.app.get_chat(str(data.get("chat_id") or ""))
                if not chat or data.get("approved") is not True:
                    raise ValueError("Applying a system prompt proposal requires your explicit confirmation.")
            prompt = str(data.get("system_prompt") or "")
            if len(prompt) > 40000:
                raise ValueError("System prompt must be 40,000 characters or fewer.")
            self.app.settings["system_prompt"] = prompt
        if "allow_project_writes" in data:
            self.app.settings["allow_project_writes"] = bool(data.get("allow_project_writes"))
        if "default_effort" in data:
            value = str(data.get("default_effort") or "thinking")
            if value not in EFFORT_INSTRUCTIONS:
                raise ValueError("Choose Thinking or Expert effort.")
            self.app.settings["default_effort"] = value
        if "always_allow" in data:
            self.app.settings["always_allow"] = bool(data.get("always_allow"))
        if "share_location" in data:
            self.app.settings["share_location"] = bool(data.get("share_location"))
            if self.app.settings["share_location"]:
                self.app.refresh_ip_info(force=True)
        if "user_name" in data:
            user_name = " ".join(str(data.get("user_name") or "").split())
            if len(user_name) > 60:
                raise ValueError("Name must be 60 characters or fewer.")
            self.app.settings["user_name"] = user_name
        if "user_avatar" in data:
            user_avatar = str(data.get("user_avatar") or "")
            if user_avatar and (len(user_avatar) > 700000 or not re.fullmatch(r"data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+", user_avatar)):
                raise ValueError("Choose a PNG, JPEG or WebP picture under 500 KB.")
            self.app.settings["user_avatar"] = user_avatar

        key_action = data.get("key_action")
        keys_changed = False
        if key_action == "add":
            provider = str(data.get("provider", "")).lower()
            group = "default"
            value = str(data.get("value") or "").strip()
            if provider not in K.PROVIDER_SPECS:
                raise ValueError("Unknown provider.")
            if len(value) < 10 or any(ch.isspace() for ch in value):
                raise ValueError("Enter a valid API key.")
            if any(item.get("value") == value for item in K.PROVIDER_KEYS):
                raise ValueError("That API key is already saved.")
            K.PROVIDER_KEYS.append({"id": uuid.uuid4().hex[:12], "provider": provider, "group": group,
                                    "label": str(data.get("label") or "Account")[:80], "value": value,
                                    "created_at": time.time()})
            keys_changed = True
        elif key_action == "edit":
            key_id = data.get("id")
            item = next((entry for entry in K.PROVIDER_KEYS if entry.get("id") == key_id), None)
            if item is None:
                raise ValueError("API key not found.")
            value = str(data.get("value") or "").strip()
            if value and (len(value) < 10 or any(ch.isspace() for ch in value)):
                raise ValueError("That API key does not look valid.")
            if value and any(entry.get("value") == value and entry.get("id") != key_id for entry in K.PROVIDER_KEYS):
                raise ValueError("That API key is already saved.")
            item["label"] = str(data.get("label") or item.get("label") or "Account")[:80]
            if value:
                item["value"] = value
            keys_changed = True
        elif key_action == "remove":
            key_id = str(data.get("id") or "")
            K.PROVIDER_KEYS[:] = [item for item in K.PROVIDER_KEYS if str(item.get("id")) != key_id]
            for group in self.app.settings.get("api_groups", []):
                if isinstance(group.get("key_ids"), list):
                    group["key_ids"] = [item for item in group["key_ids"] if str(item) != key_id]
                if str(group.get("key_id") or "") == key_id:
                    group["key_id"] = "pool"
            keys_changed = True
        elif key_action == "rename_group":
            provider = str(data.get("provider") or "").lower()
            old_group = str(data.get("old_group") or "default").strip()
            new_group = str(data.get("new_group") or "").strip()
            if provider not in K.PROVIDER_SPECS or not old_group or not new_group or len(new_group) > 50:
                raise ValueError("Enter a valid provider and group name (1–50 characters).")
            matched = [item for item in K.PROVIDER_KEYS if str(item.get("provider", "")).lower() == provider and str(item.get("group") or "default") == old_group]
            if not matched:
                raise ValueError("No API keys exist in that group.")
            for item in matched:
                item["group"] = new_group
            for group in self.app.settings.get("api_groups", []):
                if str(group.get("provider", "")).lower() == provider and str(group.get("key_group") or "default") == old_group:
                    group["key_group"] = new_group
            for remote in K.REMOTE_MODELS:
                if str(remote.get("provider", "")).lower() == provider and str(remote.get("key_group") or "default") == old_group:
                    remote["key_group"] = new_group
            keys_changed = True

        failover_action = data.get("failover_action")
        if failover_action in ("add", "edit"):
            group_id = str(data.get("id") or "")
            groups = self.app.settings.setdefault("api_groups", [])
            current = next((item for item in groups if str(item.get("id")) == group_id and item.get("source") == "failover"), None) if failover_action == "edit" else None
            if failover_action == "edit" and current is None:
                raise ValueError("Failover group not found.")
            name = str(data.get("name") or "").strip()
            if not name or len(name) > 60:
                raise ValueError("Group name must contain 1–60 characters.")
            if any(item is not current and item.get("source") == "failover" and str(item.get("name", "")).casefold() == name.casefold() for item in groups):
                raise ValueError("A failover group with that name already exists.")
            submitted = data.get("members") if isinstance(data.get("members"), list) else []
            if len(submitted) < 1 or len(submitted) > 12:
                raise ValueError("Add between 1 and 12 local model/API key entries to a group.")
            members = []
            seen = set()
            for member in submitted:
                if not isinstance(member, dict):
                    continue
                model_ref = str(member.get("model") or "").strip()
                key_id = str(member.get("key_id") or "pool")
                self.app.resolve_model_key_candidate(model_ref, key_id)
                identity = (model_ref, key_id if key_id != "pool" else "pool")
                if identity in seen:
                    continue
                seen.add(identity)
                members.append({"model": model_ref, "key_id": identity[1]})
            if len(members) < 1:
                raise ValueError("A group needs at least one valid local model or API key entry.")
            payload = {"id": group_id or uuid.uuid4().hex[:12], "name": name, "source": "failover", "members": members}
            if current:
                current.clear()
                current.update(payload)
            else:
                groups.append(payload)
        elif failover_action == "remove":
            group_id = str(data.get("id") or "")
            group = next((item for item in self.app.settings.get("api_groups", []) if str(item.get("id")) == group_id and item.get("source") == "failover"), None)
            if group is None:
                raise ValueError("Failover group not found.")
            self.app.settings["api_groups"] = [item for item in self.app.settings.get("api_groups", []) if str(item.get("id")) != group_id]
            if str(self.app.settings.get("default_route") or "") == "pool|" + group_id:
                self.app.settings["default_route"] = ""

        group_action = data.get("api_group_action")
        if group_action in ("add", "edit"):
            group_id = str(data.get("id") or "")
            groups = self.app.settings.setdefault("api_groups", [])
            current = next((item for item in groups if str(item.get("id")) == group_id), None) if group_action == "edit" else None
            if group_action == "edit" and current is None:
                raise ValueError("API group not found.")
            name = str(data.get("name") or "").strip()
            source = str(data.get("source") or "local").lower()
            if not name or len(name) > 60:
                raise ValueError("Group name must contain 1–60 characters.")
            if source not in ("local", "api"):
                raise ValueError("Choose a local model or an API model.")
            if any(item is not current and str(item.get("name", "")).casefold() == name.casefold() for item in groups):
                raise ValueError("A group with that name already exists.")
            payload = {"id": group_id or uuid.uuid4().hex[:12], "name": name, "source": source}
            if source == "local":
                local_model = str(data.get("local_model") or "")
                if not any(item.get("ref") == local_model and item.get("type") == "local" for item in self.app.list_models()):
                    raise ValueError("Choose an installed local model.")
                payload["local_model"] = local_model
                if current and current.get("remote_id"):
                    K.REMOTE_MODELS[:] = [item for item in K.REMOTE_MODELS if item.get("id") != current.get("remote_id")]
            else:
                provider = str(data.get("provider") or "").lower()
                model_id = str(data.get("model") or "").strip()
                key_group = str(data.get("key_group") or "default").strip()
                key_id = str(data.get("key_id") or "pool")
                key_ids = None
                if isinstance(data.get("key_ids"), list):
                    key_ids = []
                    for value in data.get("key_ids"):
                        value = str(value)
                        if value not in key_ids:
                            key_ids.append(value)
                    chosen = [item for item in K.PROVIDER_KEYS if str(item.get("id")) in key_ids]
                    if not chosen or len(chosen) != len(key_ids):
                        raise ValueError("Select at least one saved API key.")
                    providers = {str(item.get("provider") or "").lower() for item in chosen}
                    if len(providers) != 1:
                        raise ValueError("Select keys from one provider for a single model.")
                    provider = providers.pop()
                    key_id = key_ids[0] if len(key_ids) == 1 else "pool"
                label = str(data.get("label") or model_id).strip()[:100]
                base_url = str(data.get("base_url") or K.default_base_url(provider)).strip().rstrip("/")
                if provider not in K.PROVIDER_SPECS or not model_id:
                    raise ValueError("Choose a provider and enter its exact API model ID.")
                if not base_url.startswith(("https://", "http://")):
                    raise ValueError("The API base URL must start with http:// or https://.")
                matches = [item for item in K.PROVIDER_KEYS if str(item.get("provider", "")).lower() == provider]
                if key_id != "pool" and not any(str(item.get("id")) == key_id for item in matches):
                    raise ValueError("Choose a key from the selected provider and group, or use the whole key pool.")
                if not matches:
                    raise ValueError("Add an API key for this provider and group before saving the route.")
                payload.update({"provider": provider, "model": model_id, "label": label, "key_group": key_group,
                                "key_id": key_id, "key_ids": key_ids, "base_url": base_url,
                                "remote_id": (current or {}).get("remote_id") or uuid.uuid4().hex[:12]})
            if current:
                current.clear()
                current.update(payload)
            else:
                groups.append(payload)
            self.app.sync_api_groups()
        elif group_action == "remove":
            group_id = str(data.get("id") or "")
            group = next((item for item in self.app.settings.get("api_groups", []) if str(item.get("id")) == group_id), None)
            if group is None:
                raise ValueError("API group not found.")
            if group.get("remote_id"):
                K.REMOTE_MODELS[:] = [item for item in K.REMOTE_MODELS if item.get("id") != group.get("remote_id")]
            self.app.settings["api_groups"] = [item for item in self.app.settings.get("api_groups", []) if str(item.get("id")) != group_id]
            if str(self.app.settings.get("default_route") or "") == "group|" + group_id:
                self.app.settings["default_route"] = ""

        if keys_changed or group_action:
            K.save_config()
        self.app.settings["model"] = K.MODEL
        self.app.save_settings()
        self._json({"ok": True, "model": K.MODEL, "project_root": str(self.app.workspace()),
                    "settings": {"model": K.MODEL, "default_route": self.app.settings.get("default_route", ""),
                                 "system_prompt": self.app.editable_system_prompt(),
                                 "allow_project_writes": bool(self.app.settings.get("allow_project_writes", False)),
                                 "always_allow": bool(self.app.settings.get("always_allow", False)),
                                 "user_name": str(self.app.settings.get("user_name") or ""),
                                 "user_avatar": str(self.app.settings.get("user_avatar") or "")}})

    def _record_agent_audit(self, chat_id, title, detail, ok=True):
        chat = self.app.get_chat(str(chat_id or ""))
        if not chat:
            return
        entry = {"text": str(title)[:500], "ok": bool(ok), "detail": str(detail or "")[:4000]}
        self.app.trace(chat_id, "audit", text=str(title), ok=bool(ok), detail=str(detail or ""))
        with self.app.lock:
            target = next((item for item in reversed(chat.get("messages", [])) if item.get("role") == "assistant"), None)
            if target is None:
                target = {"role": "assistant", "content": "", "artifacts": [], "worklog": []}
                chat.setdefault("messages", []).append(target)
            worklog = target.setdefault("worklog", [])
            worklog.append(entry)
            if len(worklog) > 120:
                del worklog[:-120]
            chat["updated"] = time.time()
            self.app.save_chats()

    def _agent_write_file(self, data):
        chat_id = str(data.get("chat_id") or "")
        if data.get("approved") is not True:
            raise ValueError("The exact file change has not been approved.")
        result = self.app.apply_approved_file(chat_id, data.get("path"), data.get("content"), data.get("expected_sha256"), data.get("linked_root", ""))
        self._record_agent_audit(chat_id, "Approved file write: " + str(result.get("path")), result.get("message", "Saved"), True)
        self._json(result)

    def _write_file(self, data):
        chat_id = str(data.get("chat_id") or "")
        chat = self.app.get_chat(chat_id)
        if not chat:
            raise ValueError("Conversation not found.")
        if not self.app.settings.get('allow_project_writes') or data.get('authorized') is not True or data.get('approved') is not True:
            raise ValueError('Project writes are disabled or not approved. Enable project writes in Settings and confirm the individual Apply to project action.')
        relative = str(data.get("path") or "")
        content = str(data.get("content") or "")
        path = self.app.resolve_project_access_path(relative)
        if self.app._skip_context_name(path.name):
            raise ValueError("That file type or name is protected from direct writes.")
        if path.exists() and path.is_symlink():
            raise ValueError("Symbolic-link targets cannot be modified.")
        if path.exists() and not data.get("overwrite"):
            raise ValueError("The file already exists. Confirm overwrite in the browser first.")
        if not validate_content(relative, content).get("ok", False):
            raise ValueError("The file did not pass Kurt's validation checks.")
        path.parent.mkdir(parents=True, exist_ok=True)
        # Re-resolve after creating parent directories to prevent symlink escapes.
        path = self.app.resolve_project_access_path(relative)
        if self.app._skip_context_name(path.name):
            raise ValueError("That file type or name is protected from direct writes.")
        if path.exists() and not data.get("overwrite"):
            raise ValueError("The file appeared after the review card was created. Review the overwrite confirmation again before applying it.")
        fd, tmp_name = tempfile.mkstemp(prefix=".kurt-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                handle.write(content)
            if path.exists():
                shutil.copymode(path, tmp_name)
            os.replace(tmp_name, path)
        finally:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        self._json({"ok": True, "message": "Wrote " + relative})

    def _agent_send(self, data):
        chat_id = str(data.get("chat_id") or "")
        text = str(data.get("text") or "").strip()
        if not text:
            self._json({"error": "Message is empty."}, 400)
            return
        if len(text) > 100000:
            self._json({"error": "Message is too long."}, 400)
            return
        chat = self.app.get_chat(chat_id)
        if not chat:
            self._json({"error": "Conversation not found."}, 404)
            return
        if notebook.is_notebook(chat):
            self._json({"error": "Notebooks use normal chat, not Agent mode."}, 400)
            return
        route_info = self.app.resolve_chat_route(str(data.get("route") or ""), None)
        chat["route"] = route_info["route"]
        chat["model"] = route_info["model"]
        message_id = str(data.get("message_id") or "").strip()[:100]
        continuous = data.get("continuous")
        continuous = continuous if isinstance(continuous, bool) else None
        self._json(self.app.agent_manager.send(chat_id, text, route_info, message_id, continuous))