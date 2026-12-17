"""KurtWebApp methods for startup, API key groups, model routes, MCP servers, skills, traces, chat export and usage records."""

import kurt_web as _web_core
globals().update({name: value for name, value in vars(_web_core).items() if not name.startswith("__")})

class KurtWebAppModelsMcpAndTraces:
    def __init__(self):
        self.lock = threading.RLock()
        self.token = secrets.token_urlsafe(32)
        self.settings = _load_json(WEB_SETTINGS_FILE, {})
        self.settings.setdefault("system_prompt", "")
        self.settings.setdefault("project_root", str(Path.cwd().resolve()))
        self.settings.setdefault("model", K.MODEL)
        self.settings.setdefault("allow_project_writes", False)
        self.settings.setdefault("default_effort", "thinking")
        if self.settings.get("default_effort") == "flash":
            self.settings["default_effort"] = "thinking"
            self.save_settings()
        self.settings.pop("default_mode", None)
        self.settings.setdefault("always_allow", False)
        self.settings.setdefault("user_name", "")
        self.settings.setdefault("user_avatar", "")
        self.settings.setdefault("share_location", True)
        self.settings.setdefault("api_groups", [])
        self.settings.setdefault("mcp_servers", [])
        self.model_lock = threading.RLock()
        self.usage_lock = threading.Lock()
        self.ip_lock = threading.Lock()
        self.ip_info = {}
        self.ip_info_ts = 0.0
        self.ip_fetching = False
        self.ip_attempted = False
        self.refresh_ip_info()
        self.trace_lock = threading.Lock()
        self.mcp_media_allowlist = {}
        self.preview_caps = {}
        self.preview_lock = threading.Lock()
        self.pending_approvals = {}
        self._agent_saved_keys = list(K.PROVIDER_KEYS)
        self._agent_apply_lock = threading.Lock()
        self.agent_gate = ModelGate(self.model_lock, on_acquire=self._agent_gate_acquire, on_release=self._agent_gate_release)
        self.agent_manager = AgentManager(self)
        self._env_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="kurt-env")
        self._env_jobs = {}
        self._env_jobs_lock = threading.Lock()
        self._installed_lock = threading.Lock()
        self._installed_cache = None
        self.migrate_legacy_api_groups()
        configured_root = Path(self.settings.get("project_root") or Path.cwd()).expanduser()
        if not configured_root.exists() or not configured_root.is_dir():
            self.settings["project_root"] = str(Path.cwd().resolve())
            self.save_settings()
        self.chats = _load_json(CHATS_FILE, [])
        for saved_chat in self.chats:
            for saved_message in saved_chat.get("messages", []):
                for media_item in saved_message.get("media", []) if isinstance(saved_message.get("media"), list) else []:
                    media_path = media_item.get("path") if isinstance(media_item, dict) else None
                    if media_path:
                        self.register_mcp_media(media_path)
            saved_chat.pop('mode', None)
            saved_chat.setdefault('linked_folder', '')
        self.migrate_legacy_notebook()
        self.save_chats()
        self.prune_traces()
        self.download_job = None
        self.download_thread = None

    def migrate_legacy_api_groups(self):
        groups = self.settings.setdefault("api_groups", [])
        known = {str(item.get("remote_id") or "") for item in groups if isinstance(item, dict)}
        changed = False
        for remote in K.REMOTE_MODELS:
            remote_id = str(remote.get("id") or "")
            if not remote_id or remote_id in known:
                continue
            groups.append({
                "id": "legacy_" + remote_id, "name": remote.get("label") or remote.get("model") or "API model",
                "source": "api", "provider": remote.get("provider"), "model": remote.get("model"),
                "label": remote.get("label") or remote.get("model"), "key_group": remote.get("key_group") or "default",
                "key_id": "pool", "base_url": remote.get("base_url") or "", "remote_id": remote_id,
            })
            known.add(remote_id)
            changed = True
        if changed:
            self.save_settings()

    def sync_api_groups(self):
        for group in self.settings.get("api_groups", []):
            if group.get("source") != "api":
                continue
            remote_id = str(group.get("remote_id") or uuid.uuid4().hex[:12])
            group["remote_id"] = remote_id
            entry = next((item for item in K.REMOTE_MODELS if item.get("id") == remote_id), None)
            payload = {
                "id": remote_id, "provider": group.get("provider"), "model": group.get("model"),
                "label": group.get("label") or group.get("model"),
                "key_group": group.get("key_group") or "default",
                "base_url": group.get("base_url") or K.default_base_url(group.get("provider")),
            }
            if entry is None:
                K.REMOTE_MODELS.append(payload)
            else:
                entry.update(payload)

    @staticmethod
    def group_key_filter(group):
        ids = group.get("key_ids")
        if isinstance(ids, list):
            return {str(item) for item in ids}
        key_id = str(group.get("key_id") or "pool")
        return None if key_id == "pool" else {key_id}

    def remote_allowed_keys(self, remote):
        group = next((item for item in self.settings.get("api_groups", []) if item.get("source") == "api" and item.get("remote_id") == remote.get("id")), None)
        return None if group is None else self.group_key_filter(group)

    def api_groups_view(self):
        view = []
        for group in self.settings.get("api_groups", []):
            item = dict(group)
            if group.get("source") == "api":
                remote = next((entry for entry in K.REMOTE_MODELS if entry.get("id") == group.get("remote_id")), None)
                item["model_ref"] = K.remote_model_ref(remote) if remote else ""
            view.append(item)
        return view

    def list_chat_routes(self):
        self.sync_api_groups()
        routes = []
        local_models = []
        try:
            local_models = [item for item in self.list_models() if item.get("type") == "local"]
        except Exception:
            pass
        for model in sorted(local_models, key=lambda item: (item.get("label") or "").lower()):
            routes.append({"value": "model|" + model["ref"], "label": "Local · " + (model.get("label") or model["name"]), "kind": "local"})

        for remote in sorted(K.REMOTE_MODELS, key=lambda item: str(item.get("label") or item.get("model") or "").lower()):
            model_ref = K.remote_model_ref(remote)
            provider = str(remote.get("provider") or "").lower()
            key_group = str(remote.get("key_group") or "default")
            keys = [item for item in K.PROVIDER_KEYS if str(item.get("provider") or "").lower() == provider]
            allowed = self.remote_allowed_keys(remote)
            if allowed is not None:
                keys = [item for item in keys if str(item.get("id")) in allowed]
            model_label = str(remote.get("label") or remote.get("model") or model_ref)
            for key in sorted(keys, key=lambda item: str(item.get("label") or "Account").lower()):
                routes.append({
                    "value": "keymodel|{}|{}".format(model_ref, key.get("id")),
                    "label": "API · {} · {}".format(model_label, key.get("label") or "Account"),
                    "kind": "key",
                })

        for group in sorted(self.settings.get("api_groups", []), key=lambda item: str(item.get("name") or "").lower()):
            group_id = str(group.get("id") or "")
            if not group_id:
                continue
            if group.get("source") == "failover":
                if group.get("members"):
                    routes.append({"value": "pool|" + group_id, "label": "Group · " + str(group.get("name") or "Fallback group"), "kind": "group"})
                continue
            if group.get("source") == "local":
                model_ref = str(group.get("local_model") or "")
                if any(item.get("ref") == model_ref for item in local_models):
                    routes.append({"value": "group|" + group_id, "label": "Local · " + str(group.get("name") or "saved route"), "kind": "local"})
                continue
            provider = str(group.get("provider") or "").lower()
            pool = str(group.get("key_group") or "default")
            keys = [item for item in K.PROVIDER_KEYS if str(item.get("provider") or "").lower() == provider]
            allowed = self.group_key_filter(group)
            if allowed is not None:
                keys = [item for item in keys if str(item.get("id")) in allowed]
            remote = next((item for item in K.REMOTE_MODELS if item.get("id") == group.get("remote_id")), None)
            if remote is not None and len(keys) > 1:
                routes.append({"value": "group|" + group_id, "label": "API · " + str(group.get("name") or group.get("label") or group.get("model") or "saved route") + " · key pool", "kind": "key"})
        return routes

    def resolve_model_key_candidate(self, model_ref, key_id="pool"):
        model_ref = str(model_ref or "").strip()
        key_id = str(key_id or "pool")
        local = next((item for item in self.list_models() if item.get("ref") == model_ref and item.get("type") == "local"), None)
        if local is not None:
            if key_id not in ("", "pool"):
                raise ValueError("Local models do not use API keys.")
            return {"model": model_ref, "key_id": None, "provider_keys": None}

        remote = next((item for item in K.REMOTE_MODELS if K.remote_model_ref(item) == model_ref), None)
        if remote is None:
            raise ValueError("The selected model is no longer configured: " + (model_ref or "(empty model)"))
        provider = str(remote.get("provider") or "").lower()
        matches = [item for item in K.PROVIDER_KEYS if str(item.get("provider") or "").lower() == provider]
        allowed = self.remote_allowed_keys(remote)
        if allowed is not None:
            matches = [item for item in matches if str(item.get("id")) in allowed]
        if key_id != "pool":
            matches = [item for item in matches if str(item.get("id")) == key_id]
        if not matches:
            raise ValueError("No compatible API key is available for " + str(remote.get("label") or remote.get("model") or model_ref) + ".")
        return {
            "model": model_ref,
            "key_id": None if key_id == "pool" else key_id,
            "provider_keys": matches,
        }

    def resolve_chat_route(self, route, legacy_model=None):
        route = str(route or "").strip()
        if not route and legacy_model:
            if str(legacy_model).startswith("remote:"):
                legacy_group = next((group for group in self.settings.get("api_groups", []) if group.get("source") == "api" and group.get("remote_id") and K.remote_model_ref(next((item for item in K.REMOTE_MODELS if item.get("id") == group.get("remote_id")), {})) == legacy_model), None)
                if legacy_group:
                    route = "group|" + str(legacy_group.get("id"))
                else:
                    remote = next((item for item in K.REMOTE_MODELS if K.remote_model_ref(item) == legacy_model), None)
                    if remote:
                        provider = str(remote.get("provider") or "").lower()
                        first_key = next((item for item in K.PROVIDER_KEYS if str(item.get("provider") or "").lower() == provider), None)
                        if first_key:
                            route = "keymodel|{}|{}".format(legacy_model, first_key.get("id"))
            if not route:
                route = "model|" + str(legacy_model)

        if route.startswith("model|"):
            model_ref = route.split("|", 1)[1]
            candidate = self.resolve_model_key_candidate(model_ref, "pool")
            return {**candidate, "route": route, "candidates": [candidate]}

        if route.startswith("keymodel|"):
            parts = route.split("|", 2)
            if len(parts) != 3:
                raise ValueError("Choose a model and API key.")
            candidate = self.resolve_model_key_candidate(parts[1], parts[2])
            return {**candidate, "route": route, "candidates": [candidate]}

        if route.startswith("pool|"):
            group_id = route.split("|", 1)[1]
            group = next((item for item in self.settings.get("api_groups", []) if str(item.get("id")) == group_id and item.get("source") == "failover"), None)
            if not group:
                raise ValueError("That failover group no longer exists. Choose another route.")
            candidates = []
            errors = []
            for member in group.get("members", []):
                try:
                    candidate = self.resolve_model_key_candidate(member.get("model"), member.get("key_id", "pool"))
                    candidate["member_label"] = str(member.get("label") or candidate["model"])
                    candidates.append(candidate)
                except Exception as exc:
                    errors.append(str(exc))
            if not candidates:
                raise ValueError("No usable model/key entries remain in this group. " + (errors[0] if errors else "Edit the group and add valid entries."))
            return {"model": candidates[0]["model"], "key_id": candidates[0].get("key_id"), "provider_keys": candidates[0].get("provider_keys"), "route": route, "candidates": candidates}

        parts = route.split("|")
        if len(parts) not in (2, 3) or parts[0] not in ("group", "key"):
            raise ValueError("Choose a local model, API key, or configured group first.")
        group_id = parts[1]
        group = next((item for item in self.settings.get("api_groups", []) if str(item.get("id")) == group_id), None)
        if not group:
            raise ValueError("That chat group no longer exists. Choose another route.")
        if group.get("source") == "local":
            if parts[0] == "key":
                raise ValueError("A local-model group does not use API keys.")
            candidate = self.resolve_model_key_candidate(group.get("local_model"), "pool")
            return {**candidate, "route": route, "candidates": [candidate]}
        self.sync_api_groups()
        remote = next((item for item in K.REMOTE_MODELS if item.get("id") == group.get("remote_id")), None)
        if remote is None:
            raise ValueError("The API model for this group is not configured.")
        model_ref = K.remote_model_ref(remote)
        key_id = "pool"
        if parts[0] == "key":
            if len(parts) != 3:
                raise ValueError("Choose the specific API key.")
            key_id = parts[2]
            configured_key = str(group.get("key_id") or "pool")
            if configured_key != "pool" and configured_key != key_id:
                raise ValueError("This group is restricted to a different API key.")
        elif len(parts) == 3:
            raise ValueError("Invalid group route.")
        elif group.get("key_id") and group.get("key_id") != "pool":
            key_id = str(group.get("key_id"))
        candidate = self.resolve_model_key_candidate(model_ref, key_id)
        return {**candidate, "route": route, "candidates": [candidate]}

    def generate_chat_title(self, user_text, assistant_text, model):
        prompt = [
            {"role": "system", "content": "Create a concise semantic conversation title of 3–7 words in the same language as the user's request. Summarize the core task or objective using the whole request. Do NOT copy the opening words, quote the beginning, or merely shorten the first sentence. Prefer a clear subject-plus-outcome title. Return only the title, with no quotes, numbering, or explanation."},
            {"role": "user", "content": "Full user request:\n" + str(user_text)[:1800] + "\n\nAssistant context (optional):\n" + str(assistant_text)[:500]},
        ]
        try:
            chunks = []
            stream = K.stream_chat(prompt, model=model, think=False, temperature=0.2, max_tokens=32)
            for kind, chunk in stream:
                kind_name = str(kind or "").lower().replace("-", "_")
                if kind_name == "content" and chunk:
                    chunks.append(str(chunk))
            title = " ".join("".join(chunks).strip().strip("\"'`* ").split())
            title = re.sub(r"^(title|chat title)\s*:\s*", "", title, flags=re.I).strip(" \"'`.-")
            if title:
                return title[:58].rstrip()
        except Exception:
            pass
        clean = re.sub(r"```[\s\S]*?```|https?://\S+", " ", str(user_text or ""))
        clean = re.sub(r"(?i)^\s*(?:please\s+)?(?:can you|could you|would you|help me|modify|change|update|fix|make|create|build|write|generate|implement)\b", " ", clean)
        words = re.findall(r"[A-Za-z0-9][A-Za-z0-9+#.-]*", clean)
        stop = {"the","a","an","and","or","to","for","of","in","on","with","from","this","that","it","my","me","i","you","your","so","also","please","can","could","would","should","will","be","is","are","was","were","do","does","did","not","don't","doesn't","when","where","what","why","how","as","at","by","into","then","than","just","all","any","use","using","want","need","able","make","made"}
        useful = [word for word in words if word.lower() not in stop]
        fallback = " ".join(useful[:6]).strip().title()
        return fallback[:58].rstrip() or "New conversation"

    @property
    def skills_directory(self):
        return CONFIG_DIR / "web_skills"

    def mcp_server_summaries(self):
        result = []
        for item in self.settings.get("mcp_servers", []):
            if not isinstance(item, dict):
                continue
            result.append({
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or "MCP server"),
                "transport": str(item.get("transport") or "stdio"),
                "command": str(item.get("command") or ""),
                "url_display": (urllib.parse.urlunsplit((urllib.parse.urlparse(str(item.get("url") or "")).scheme,
                    urllib.parse.urlparse(str(item.get("url") or "")).netloc,
                    urllib.parse.urlparse(str(item.get("url") or "")).path, "", "")) if item.get("url") else ""),
                "args_count": len(item.get("args") or []),
                "env_names": sorted(str(key) for key in (item.get("env") or {}).keys()),
                "header_names": sorted(str(key) for key in (item.get("headers") or {}).keys()),
                "enabled": bool(item.get("enabled", True)),
                "tools_count": len(item.get("tools") or []),
                "last_error": str(item.get("last_error") or "")[:500],
            })
        return result

    def mcp_tools_view(self):
        result = []
        for server in self.settings.get("mcp_servers", []):
            if not isinstance(server, dict) or not server.get("enabled", True):
                continue
            prefix = re.sub(r"[^a-z0-9]+", "-", str(server.get("name") or "server").lower()).strip("-") or "server"
            for tool in server.get("tools", []):
                if not isinstance(tool, dict) or not tool.get("name"):
                    continue
                tool_slug = re.sub(r"[^a-z0-9]+", "-", str(tool.get("name")).lower()).strip("-") or "tool"
                result.append({
                    "command": prefix + "." + tool_slug,
                    "server_id": str(server.get("id") or ""),
                    "server_name": str(server.get("name") or "MCP server"),
                    "tool_name": str(tool.get("name")),
                    "description": str(tool.get("description") or "")[:500],
                    "input_schema": tool.get("inputSchema") if isinstance(tool.get("inputSchema"), dict) else {"type": "object", "properties": {}},
                })
        # Commands must be unique for the slash picker.
        seen = set()
        for item in result:
            base = item["command"]
            if base in seen:
                item["command"] = base + "-" + item["server_id"][:4]
            seen.add(item["command"])
        return result

    def image_generation_mcp_tools(self):
        """Return connected MCP tools that plausibly provide image generation."""
        matches = []
        for tool in self.mcp_tools_view():
            searchable = " ".join((
                str(tool.get("server_name") or ""),
                str(tool.get("tool_name") or ""),
                str(tool.get("description") or ""),
            ))
            if IMAGE_GENERATION_TOOL_RE.search(searchable):
                matches.append(tool)
        return matches

    def find_mcp_server(self, server_id):
        return next((item for item in self.settings.get("mcp_servers", []) if str(item.get("id")) == str(server_id)), None)

    def connect_mcp_server(self, data):
        servers = self.settings.setdefault("mcp_servers", [])
        server_id = str(data.get("id") or "")
        existing = self.find_mcp_server(server_id) if server_id else None
        config = validate_mcp_config(data, existing=existing)
        if existing:
            index = servers.index(existing)
            servers[index] = config
        else:
            servers.append(config)
        self.save_settings()
        try:
            tools = list_mcp_tools(config, timeout=120)
            config["tools"] = [{
                "name": str(item.get("name") or "")[:120],
                "description": str(item.get("description") or "")[:2000],
                "inputSchema": item.get("inputSchema") if isinstance(item.get("inputSchema"), dict) else {"type": "object", "properties": {}},
            } for item in tools if item.get("name")]
            config["enabled"] = True
            config["last_error"] = ""
            config["connected_at"] = time.time()
        except Exception as exc:
            config["enabled"] = False
            config["last_error"] = str(exc)[:500]
            self.save_settings()
            raise MCPError("Saved the MCP configuration, but connection failed: " + str(exc)) from exc
        self.save_settings()
        return config

    def register_mcp_media(self, value):
        try:
            path = Path(str(value)).expanduser()
            if path.is_symlink():
                return None
            path = path.resolve(strict=True)
            if not path.is_file() or path.stat().st_size > 200 * 1024 * 1024:
                return None
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if not (mime.startswith("image/") or mime.startswith("video/")):
                return None
            self.mcp_media_allowlist[str(path)] = time.time() + 86400
            return {"path": str(path), "name": path.name, "mime_type": mime,
                    "kind": "video" if mime.startswith("video/") else "image"}
        except (OSError, ValueError):
            return None

    def normalize_mcp_result(self, result):
        text_parts = []
        media = []
        media_paths = set()
        def inspect_value(value):
            if isinstance(value, dict):
                uri = value.get("uri")
                if isinstance(uri, str) and uri.startswith("file://"):
                    from urllib.parse import unquote as _unquote
                    media_paths.add(_unquote(uri[7:]))
                for child in value.values():
                    inspect_value(child)
            elif isinstance(value, list):
                for child in value:
                    inspect_value(child)
            elif isinstance(value, str):
                for line in value.splitlines():
                    for match in re.finditer(r"(?:file://)?(/[^\r\n<>\"'`]*?\.(?:png|jpe?g|webp|gif|avif|mp4|webm|mov|m4v))(?=$|[\s)\]}>;,])", line, re.I):
                        candidate = match.group(1).strip().rstrip(".,;)")
                        if candidate:
                            media_paths.add(candidate)
        for item in result.get("content", []) if isinstance(result, dict) else []:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            inspect_value(item)
            if kind == "text":
                text_parts.append(str(item.get("text") or ""))
                inspect_value(item.get("text") or "")
            elif kind == "image" and item.get("data"):
                mime = str(item.get("mimeType") or "image/png")
                if mime not in ("image/png", "image/jpeg", "image/webp", "image/gif"):
                    mime = "image/png"
                try:
                    import base64
                    raw = base64.b64decode(item["data"], validate=True)
                    if len(raw) <= 15 * 1024 * 1024:
                        out_dir = CONFIG_DIR / "mcp_outputs"
                        out_dir.mkdir(parents=True, exist_ok=True)
                        extension = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}[mime]
                        output = out_dir / (uuid.uuid4().hex + extension)
                        output.write_bytes(raw)
                        try: output.chmod(0o600)
                        except OSError: pass
                        media_paths.add(str(output))
                except Exception:
                    text_parts.append("[An image was returned but could not be decoded.] ")
            elif kind == "resource":
                resource = item.get("resource") if isinstance(item.get("resource"), dict) else {}
                inspect_value(resource)
                if resource.get("text"):
                    text_parts.append(str(resource.get("text")))
        inspect_value(result.get("structuredContent", {}) if isinstance(result, dict) else {})
        for path in sorted(media_paths):
            item = self.register_mcp_media(path)
            if item:
                media.append(item)
        content = "\n\n".join(part for part in text_parts if part.strip()).strip()
        if not content and media:
            content = "MCP tool completed and returned {} media file(s).".format(len(media))
        if not content and not media:
            content = "The MCP tool completed without returning displayable content."
        return {"content": content[:300000], "media": media[:20]}

    def save_skill(self, data):
        return save_skill(self.skills_directory, data)

    def save_settings(self):
        _atomic_json(WEB_SETTINGS_FILE, self.settings)

    def trace_path(self, chat_id, rotated=False):
        chat_id = str(chat_id or "")
        if not CHAT_ID_RE.fullmatch(chat_id):
            return None
        return TRACE_DIR / (chat_id + (".jsonl.1" if rotated else ".jsonl"))

    def _trace_secrets(self):
        values = {str(item.get("value")) for item in K.PROVIDER_KEYS if isinstance(item, dict) and len(str(item.get("value") or "")) >= 8}
        for server in self.settings.get("mcp_servers", []):
            if not isinstance(server, dict):
                continue
            for field in ("headers", "env"):
                mapping = server.get(field)
                if isinstance(mapping, dict):
                    values.update(str(item) for item in mapping.values() if len(str(item or "")) >= 8)
        return sorted(values, key=len, reverse=True)

    def _redact(self, text):
        for secret in self._trace_secrets():
            if secret in text:
                text = text.replace(secret, "[REDACTED]")
        return TRACE_SECRET_RE.sub("[REDACTED]", text)

    def trace(self, chat_id, event, **fields):
        try:
            path = self.trace_path(chat_id)
            if path is None:
                return
            now = time.time()
            record = {
                "ts": round(now, 3),
                "time": datetime.datetime.fromtimestamp(now).astimezone().isoformat(timespec="milliseconds"),
                "event": str(event),
            }
            for key, value in fields.items():
                if value is not None:
                    record[key] = _trace_value(value)
            line = self._redact(json.dumps(record, ensure_ascii=False, default=str))
            with self.trace_lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    path.parent.chmod(0o700)
                except OSError:
                    pass
                try:
                    if path.stat().st_size > MAX_TRACE_FILE_BYTES:
                        os.replace(path, self.trace_path(chat_id, rotated=True))
                except FileNotFoundError:
                    pass
                fresh = not path.exists()
                with open(path, "a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
                if fresh:
                    try:
                        path.chmod(0o600)
                    except OSError:
                        pass
        except Exception:
            pass

    def read_trace(self, chat_id):
        records, notes = [], []
        for rotated in (True, False):
            path = self.trace_path(chat_id, rotated=rotated)
            if path is None or not path.is_file():
                continue
            if rotated:
                notes.append("The trace log passed {} MB and was rotated. This export holds the older and current segments; anything older was discarded.".format(MAX_TRACE_FILE_BYTES // (1024 * 1024)))
            with self.trace_lock:
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError as exc:
                    notes.append("Could not read {}: {}".format(path.name, exc))
                    continue
            for number, line in enumerate(text.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except ValueError:
                    notes.append("{} line {} was unreadable and was skipped.".format(path.name, number))
                    continue
                if isinstance(value, dict):
                    records.append(value)
        records.sort(key=lambda item: item.get("ts", 0) if isinstance(item.get("ts"), (int, float)) else 0)
        return records, notes

    def delete_trace(self, chat_id):
        for rotated in (False, True):
            path = self.trace_path(chat_id, rotated=rotated)
            if path is not None:
                try:
                    path.unlink()
                except OSError:
                    pass

    def prune_traces(self):
        try:
            known = {str(chat.get("id")) for chat in self.chats}
            for path in TRACE_DIR.glob("*.jsonl*"):
                if path.name.split(".", 1)[0] not in known:
                    try:
                        path.unlink()
                    except OSError:
                        pass
        except Exception:
            pass

    @staticmethod
    def _iso(value):
        try:
            return datetime.datetime.fromtimestamp(float(value)).astimezone().isoformat(timespec="seconds")
        except (TypeError, ValueError, OverflowError, OSError):
            return None

    def export_chat(self, chat_id):
        chat = self.get_chat(chat_id)
        if not chat:
            raise ValueError("Conversation not found.")
        self.agent_manager.flush(chat_id)
        with self.lock:
            snapshot = json.loads(json.dumps(chat, ensure_ascii=False, default=str))
        messages = snapshot.pop("messages", []) or []
        agent_state = snapshot.pop("agent", None)
        for message in messages:
            if isinstance(message, dict) and isinstance(message.get("ts"), (int, float)):
                message["time"] = self._iso(message["ts"])
        records, trace_notes = self.read_trace(chat_id)
        notes = list(trace_notes)
        if not records:
            notes.append("No detailed trace exists for this conversation. It was created before tracing was added, or nothing has run since. "
                         "Messages, work logs and the saved agent state are still included.")
        try:
            root = self.chat_work_root(chat_id, create=False)
            files = self._snapshot_outputs(root, limit=500)
            workspace = {
                "root": str(root), "linked": bool(snapshot.get("linked_folder")),
                "files": [{"path": rel, "bytes": size, "modified": self._iso(mtime / 1e9)} for rel, (size, mtime) in sorted(files.items())],
                "truncated": len(files) >= 500,
            }
        except Exception as exc:
            workspace = {"error": str(exc)}
        running = False
        with self.agent_manager.lock:
            swarm = self.agent_manager.swarms.get(chat_id)
            running = bool(swarm is not None and swarm.running)
        return {
            "format": "kurt-chat-export",
            "version": 1,
            "exported_at": self._iso(time.time()),
            "app": {"kurt_version": getattr(K, "__version__", ""), "python": sys.version.split()[0],
                    "platform": platform.platform(), "default_model": K.MODEL},
            "settings": {"always_allow": bool(self.settings.get("always_allow")),
                         "allow_project_writes": bool(self.settings.get("allow_project_writes"))},
            "chat": {
                "id": snapshot.get("id"), "title": snapshot.get("title"),
                "mode": "agent" if isinstance(agent_state, dict) else "normal",
                "agent_running": running,
                "model": snapshot.get("model"), "route": snapshot.get("route"), "effort": snapshot.get("effort"),
                "linked_folder": snapshot.get("linked_folder", ""), "pinned": bool(snapshot.get("pinned")),
                "created": self._iso(snapshot.get("created")), "updated": self._iso(snapshot.get("updated")),
                "message_count": len(messages),
            },
            "notes": notes + [
                "Configured API keys, MCP header/env values and token-shaped strings (sk-..., Bearer ...) are redacted from this whole file, including message text.",
                "timeline is chronological. Model request records hold message sizes and the final message sent, not the full system prompt or history; model_response records hold the full raw reply and reasoning.",
                "Individual text fields over {} characters are truncated in the timeline.".format(TRACE_FIELD_LIMIT),
            ],
            "messages": messages,
            "agent_state": agent_state if isinstance(agent_state, dict) else None,
            "timeline": records,
            "workspace": workspace,
        }

    def save_chats(self):
        ordered = sorted(
            self.chats,
            key=lambda item: (bool(item.get("pinned")), item.get("updated", 0)),
            reverse=True,
        )
        kept, plain = [], 0
        for item in ordered:
            if notebook.is_notebook(item):
                kept.append(item)
            elif plain < MAX_CHATS:
                kept.append(item)
                plain += 1
        self.chats = kept
        _atomic_json(CHATS_FILE, self.chats)

    def record_usage(self, chat_id, model, route, input_tokens, output_tokens, estimated, seconds):
        input_tokens = max(0, int(input_tokens or 0))
        output_tokens = max(0, int(output_tokens or 0))
        if input_tokens + output_tokens <= 0:
            return
        entry = {
            "ts": time.time(), "chat_id": str(chat_id or ""), "model": str(model or "unknown"),
            "route": str(route or ""), "input_tokens": input_tokens, "output_tokens": output_tokens,
            "estimated": bool(estimated), "seconds": round(float(seconds or 0), 2),
        }
        with self.usage_lock:
            records = _load_json(USAGE_FILE, [])
            records.append(entry)
            _atomic_json(USAGE_FILE, records[-MAX_USAGE_RECORDS:])