"""Handler methods for HTTP request routing: GET, POST, DELETE and file previews."""

import kurt_web as _web_core
globals().update({name: value for name, value in vars(_web_core).items() if not name.startswith("__")})

class KurtHandlerRoutes:
    @property
    def app(self):
        return self.server.app

    def log_message(self, fmt, *args):
        return

    def _host_ok(self):
        host = self.headers.get("Host", "").split(":", 1)[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1")

    def _authorized(self):
        if not self._host_ok():
            return False
        origin = self.headers.get("Origin")
        if origin:
            try:
                origin_host = urlparse(origin).hostname
            except Exception:
                return False
            if origin_host not in ("127.0.0.1", "localhost", "::1"):
                return False
        supplied = self.headers.get("X-Kurt-Token", "")
        return hmac.compare_digest(supplied, self.app.token)

    def _json(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        origin = self.headers.get("Origin", "")
        if origin:
            try:
                origin_host = urlparse(origin).hostname
            except Exception:
                origin_host = None
            if origin_host in ("127.0.0.1", "localhost", "::1"):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Invalid request size.")
        if length < 0 or length > MAX_BODY:
            raise ValueError("Request is too large (maximum 32 MB).")
        data = self.rfile.read(length) if length else b"{}"
        value = json.loads(data.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("JSON request body must be an object.")
        return value

    def _need_auth(self):
        if not self._authorized():
            self._json({"error": "Local session authorization failed. Reload the Kurt page."}, 403)
            return False
        return True

    def do_OPTIONS(self):
        if not self._host_ok():
            self.send_error(403)
            return
        origin = self.headers.get("Origin", "")
        if origin:
            try:
                origin_host = urlparse(origin).hostname
            except Exception:
                origin_host = None
            if origin_host not in ("127.0.0.1", "localhost", "::1"):
                self.send_error(403)
                return
        self.send_response(204)
        self.send_header("Allow", "GET, POST, DELETE, OPTIONS")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Kurt-Token")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            if not self._host_ok():
                self.send_error(403)
                return
            data = HTML_PAGE.replace("__TOKEN__", self.app.token).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline'; font-src 'self' data: https://cdn.jsdelivr.net; connect-src 'self'; img-src 'self' data: blob:; media-src 'self' blob: data:; frame-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)
            return
        if parsed.path == "/api/mcp/media":
            self._serve_mcp_media(parsed)
            return
        if parsed.path.startswith("/preview/"):
            self._serve_preview(parsed)
            return
        if not self._need_auth():
            return
        try:
            if parsed.path == "/api/bootstrap":
                providers = [{"id": key, "label": value.get("label", key)} for key, value in K.PROVIDER_SPECS.items()]
                self._json({
                    "models": self.app.list_models(), "routes": self.app.list_chat_routes(), "providers": providers,
                    "keys": self.app.sanitized_keys(), "api_groups": self.app.api_groups_view(),
                    "mcp_servers": self.app.mcp_server_summaries(), "mcp_tools": self.app.mcp_tools_view(),
                    "skills": list_skills(self.app.skills_directory),
                    "settings": {"model": K.MODEL, "default_route": self.app.settings.get("default_route", ""), "system_prompt": self.app.editable_system_prompt(), "allow_project_writes": bool(self.app.settings.get("allow_project_writes", False)), "always_allow": bool(self.app.settings.get("always_allow", False)), "user_name": str(self.app.settings.get("user_name") or ""), "user_avatar": str(self.app.settings.get("user_avatar") or ""), "share_location": bool(self.app.settings.get("share_location", True))},
                    "project_root": str(self.app.workspace()),
                })
            elif parsed.path == "/api/notebook":
                chat = self.app.get_chat(str((parse_qs(parsed.query).get("chat_id") or [""])[0]))
                if not notebook.is_notebook(chat):
                    raise ValueError("Notebook not found.")
                with self.app.lock:
                    if notebook.prune_expired(chat):
                        self.app.save_chats()
                self._json({"notes": notebook.notes_of(chat)})
            elif parsed.path == "/api/agent/poll":
                args = parse_qs(parsed.query)
                try:
                    after = int((args.get("after") or ["-1"])[0])
                except ValueError:
                    after = -1
                self._json(self.app.agent_manager.poll(
                    str((args.get("chat_id") or [""])[0]), after, str((args.get("epoch") or [""])[0])))
            elif parsed.path == "/api/chats":
                with self.app.lock:
                    chats = [{
                        "id": c["id"], "title": c.get("title", "New conversation"),
                        "updated": c.get("updated", 0), "pinned": bool(c.get("pinned", False)),
                        "notebook": notebook.is_notebook(c),
                    } for c in self.app.chats]
                self._json({"chats": chats})
            elif parsed.path.startswith("/api/chats/"):
                chat_id = unquote(parsed.path.rsplit("/", 1)[-1])
                chat = self.app.get_chat(chat_id)
                if not chat:
                    self._json({"error": "Conversation not found."}, 404)
                else:
                    try:
                        working_root = str(self.app.chat_work_root(chat["id"]).resolve())
                    except Exception:
                        working_root = str(chat.get("linked_folder") or "")
                    is_nb = notebook.is_notebook(chat)
                    if is_nb:
                        with self.app.lock:
                            if notebook.prune_expired(chat):
                                self.app.save_chats()
                    self._json({
                        "id": chat["id"], "title": chat.get("title"), "model": chat.get("model"), "route": chat.get("route", ""),
                        "effort": "thinking" if chat.get("effort") == "flash" else chat.get("effort", "thinking"), "linked_folder": chat.get("linked_folder", ""),
                        "working_root": working_root,
                        "pinned": bool(chat.get("pinned", False)), "messages": chat.get("messages", []),
                        "agent_mode": isinstance(chat.get("agent"), dict),
                        "notebook": is_nb,
                        "notes": notebook.notes_of(chat),
                    })
            elif parsed.path == "/api/usage":
                self._json(self.app.usage_summary())
            elif parsed.path == "/api/download/status":
                with self.app.lock:
                    self._json({"job": dict(self.app.download_job) if self.app.download_job else None})
            elif parsed.path == "/api/context/status":
                args = parse_qs(parsed.query)
                chat_id = str(args.get("chat_id", [""])[0])
                chat = self.app.get_chat(chat_id)
                if not chat:
                    self._json({"error": "Conversation not found."}, 404)
                    return
                items = self.app.context_file_list(chat_id)
                self._json({"files": len(items), "items": items})
            elif parsed.path == "/api/chat/files":
                args = parse_qs(parsed.query)
                self._json(self.app.chat_files(str(args.get("chat_id", [""])[0])))
            elif parsed.path == "/api/context/preview":
                args = parse_qs(parsed.query)
                chat_id = str(args.get("chat_id", [""])[0])
                chat = self.app.get_chat(chat_id)
                if not chat:
                    self._json({"error": "Conversation not found."}, 404)
                    return
                relative = self.app._safe_context_relative(args.get("path", [""])[0])
                image_path = self.app.resolve_chat_path(self.app.chat_workspace(chat_id), relative)
                if not image_path.is_file() or image_path.is_symlink():
                    self._json({"error": "Attachment not found."}, 404)
                    return
                content_type = mimetypes.guess_type(image_path.name)[0] or "application/octet-stream"
                if not content_type.startswith("image/") or image_path.stat().st_size > 10 * 1024 * 1024:
                    self._json({"error": "Only images up to 10 MB can be previewed."}, 400)
                    return
                payload = image_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(payload)
            elif parsed.path == "/api/chat/export":
                args = parse_qs(parsed.query)
                chat_id = str(args.get("chat_id", [""])[0])
                report = self.app.export_chat(chat_id)
                payload = self.app._redact(json.dumps(report, ensure_ascii=False, indent=2, default=str)).encode("utf-8")
                slug = re.sub(r"[^A-Za-z0-9]+", "-", str(report["chat"].get("title") or "")).strip("-")[:40] or "chat"
                stamp = time.strftime("%Y%m%d-%H%M%S")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="kurt-{}-{}-{}.json"'.format(slug, chat_id[:8], stamp))
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(payload)
            elif parsed.path == "/api/workspace/export":
                args = parse_qs(parsed.query)
                chat_id = str(args.get("chat_id", [""])[0])
                chat = self.app.get_chat(chat_id)
                if not chat:
                    self._json({"error": "Conversation not found."}, 404)
                    return
                payload = self.app.workspace_archive(chat_id)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", 'attachment; filename="kurt-workspace-' + chat_id[:8] + '.zip"')
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
            elif parsed.path == "/api/agent/files":
                args = parse_qs(parsed.query)
                chat = self.app.get_chat(str(args.get("chat_id", [""])[0]))
                if not chat:
                    raise ValueError("Conversation not found.")
                path, items = self.app.list_agent_directory(args.get("path", [""])[0])
                parent = str(path.parent) if path.parent != path else None
                self._json({"path": str(path), "parent": parent,
                            "items": [{"name": item["name"], "path": item["path"], "directory": item["directory"],
                                       "size": K.fmt_bytes(item["size"]) if item["size"] else "", "symlink": item.get("symlink", False)}
                                      for item in items]})
            elif parsed.path == "/api/files":
                args = parse_qs(parsed.query)
                chat = self.app.get_chat(str(args.get("chat_id", [""])[0]))
                if not chat:
                    raise ValueError("Conversation not found.")
                folder, items = self.app.list_agent_directory(args.get("path", [""])[0] or str(self.app.chat_work_root(chat["id"])))
                relative = str(folder)
                parent_path = "" if not relative else str(Path(relative).parent).replace("\\", "/")
                parent = None if not relative else ("" if parent_path == "." else parent_path)
                self._json({"path": relative, "parent": parent, "items": [{"name": item["name"], "path": item["path"], "directory": item["directory"], "size": K.fmt_bytes(item["size"]) if item["size"] else ""} for item in items]})
            else:
                self._json({"error": "Not found."}, 404)
        except Exception as exc:
            self._json({"error": str(exc)}, 400)

    def do_DELETE(self):
        if not self._need_auth():
            return
        parsed = urlparse(self.path)
        if parsed.path not in ("/api/files", "/api/files/delete", "/api/agent/files", "/api/agent/file", "/api/agent/file/delete"):
            self._json({"error": "Not found."}, 404)
            return
        try:
            data = self._body()
            args = parse_qs(parsed.query)
            chat_id = str(data.get("chat_id") or args.get("chat_id", [""])[0])
            target_path = str(data.get("path") or args.get("path", [""])[0])
            if data.get("approved") is not True:
                raise ValueError("File deletion requires explicit user approval.")
            reviewed = self.app.prepare_file_deletion(chat_id, target_path)
            expected_hash = str(data.get("expected_sha256") or reviewed["sha256"])
            linked_root = data.get("linked_root") if "linked_root" in data else reviewed["linked_root"]
            result = self.app.delete_approved_file(
                chat_id, reviewed["path"], expected_hash, linked_root,
                data.get("device", reviewed["device"]), data.get("inode", reviewed["inode"]))
            self._record_agent_audit(chat_id, "Deleted approved local file: " + result["path"], result["message"], True)
            self._json(result)
        except Exception as exc:
            self._json({"error": str(exc)}, 400)

    def do_POST(self):
        if not self._need_auth():
            return
        parsed = urlparse(self.path)
        data = {}
        try:
            data = self._body()
            if parsed.path == "/api/settings":
                self._settings(data)
            elif parsed.path == "/api/notebooks":
                chat = self.app.create_notebook(data.get("name"))
                self._json({"id": chat["id"]})
            elif parsed.path == "/api/notebook":
                chat = self.app.get_chat(str(data.get("chat_id") or ""))
                if not notebook.is_notebook(chat):
                    raise ValueError("Notebook not found.")
                if data.get("action") != "delete":
                    raise ValueError("Unknown notebook action.")
                with self.app.lock:
                    notebook.delete(chat, data.get("id"))
                    self.app.save_chats()
                self._json({"notes": notebook.notes_of(chat)})
            elif parsed.path == "/api/mcp/connect":
                config = self.app.connect_mcp_server(data)
                self._json({"ok": True, "server_id": config["id"], "tools_count": len(config.get("tools", []))})
            elif parsed.path == "/api/mcp/refresh":
                server = self.app.find_mcp_server(data.get("server_id"))
                if not server: raise ValueError("MCP server not found.")
                config = self.app.connect_mcp_server({"id": server["id"], "name": server["name"],
                    "transport": server.get("transport", "stdio"), "command": server.get("command", ""),
                    "url": server.get("url", ""), "args": server.get("args", [])})
                self._json({"ok": True, "tools_count": len(config.get("tools", []))})
            elif parsed.path == "/api/mcp/toggle":
                server = self.app.find_mcp_server(data.get("server_id"))
                if not server: raise ValueError("MCP server not found.")
                server["enabled"] = bool(data.get("enabled"))
                self.app.save_settings()
                self._json({"ok": True, "enabled": server["enabled"]})
            elif parsed.path == "/api/mcp/remove":
                server_id = str(data.get("server_id") or "")
                servers = self.app.settings.get("mcp_servers", [])
                if not any(str(item.get("id")) == server_id for item in servers): raise ValueError("MCP server not found.")
                self.app.settings["mcp_servers"] = [item for item in servers if str(item.get("id")) != server_id]
                self.app.save_settings()
                self._json({"ok": True})
            elif parsed.path == "/api/mcp/call":
                self._mcp_call(data)
            elif parsed.path == "/api/skills/read":
                skill = get_skill(self.app.skills_directory, str(data.get("id") or ""))
                if not skill: raise ValueError("Skill not found.")
                self._json({"ok": True, "skill": skill})
            elif parsed.path == "/api/skills/save":
                skill = self.app.save_skill(data)
                self._json({"ok": True, "skill": skill})
            elif parsed.path == "/api/skills/delete":
                delete_skill(self.app.skills_directory, str(data.get("id") or ""))
                self._json({"ok": True})
            elif parsed.path == "/api/usage/reset":
                if data.get("approved") is not True:
                    raise ValueError("Resetting usage statistics requires explicit confirmation.")
                self.app.reset_usage()
                self._json({"ok": True})
            elif parsed.path == "/api/models/delete":
                self._delete_model(data)
            elif parsed.path == "/api/files/delete/prepare":
                chat_id = str(data.get("chat_id") or "")
                reviewed = self.app.prepare_file_deletion(chat_id, data.get("path"))
                self._json({key: reviewed[key] for key in ("path", "sha256", "size", "linked_root", "device", "inode")})
            elif parsed.path in ("/api/files/delete", "/api/agent/file/delete"):
                chat_id = str(data.get("chat_id") or "")
                if data.get("approved") is not True:
                    raise ValueError("File deletion requires explicit confirmation.")
                expected_hash = str(data.get("expected_sha256") or "")
                if not expected_hash:
                    raise ValueError("The file must be reviewed before deletion. Reopen the confirmation and try again.")
                linked_root = data.get("linked_root") if "linked_root" in data else None
                result = self.app.delete_approved_file(
                    chat_id, data.get("path"), expected_hash, linked_root,
                    data.get("device"), data.get("inode"))
                self._record_agent_audit(chat_id, "Deleted approved local file: " + result["path"], result["message"], True)
                self._json(result)
            elif parsed.path == "/api/approval/respond":
                approval_id = str(data.get("approval_id") or "")
                with self.app.lock:
                    pending = self.app.pending_approvals.get(approval_id)
                    if not pending or pending.get("chat_id") != str(data.get("chat_id") or ""):
                        raise ValueError("That approval request is no longer pending.")
                    if pending.get("approved") is not None:
                        raise ValueError("A decision has already been submitted for this action.")
                    approved = data.get("approved") is True
                    if approved and data.get("always") is True:
                        self.app.settings["always_allow"] = True
                        self.app.save_settings()
                    pending["approved"] = approved
                    pending["event"].set()
                self.app.trace(pending.get("chat_id"), "approval.decision", approval_id=approval_id, approved=approved,
                               always_allow=bool(approved and data.get("always") is True))
                self._json({"ok": True, "approved": approved})
            elif parsed.path == "/api/workspace/pick-folder":
                chosen = ""
                cancelled = False
                try:
                    if sys.platform == "darwin":
                        script = 'POSIX path of (choose folder with prompt "Link a folder to this Kurt session")'
                        result = subprocess.run(["/usr/bin/osascript", "-e", script],
                                                capture_output=True, text=True, timeout=300, check=False)
                        if result.returncode == 0:
                            chosen = result.stdout.strip()
                            if len(chosen) > 1:
                                chosen = chosen.rstrip("/")
                        elif "-128" in (result.stderr or ""):
                            cancelled = True
                    else:
                        picker = ("import tkinter as tk\nfrom tkinter import filedialog\n"
                                  "r = tk.Tk(); r.withdraw()\n"
                                  "try: r.attributes('-topmost', True)\nexcept Exception: pass\n"
                                  "print(filedialog.askdirectory(title='Link a folder to this Kurt session', mustexist=True) or '')\n")
                        result = subprocess.run([sys.executable, "-c", picker],
                                                capture_output=True, text=True, timeout=300, check=False)
                        if result.returncode == 0:
                            chosen = result.stdout.strip()
                            cancelled = not chosen
                except Exception:
                    chosen = ""
                self._json({"path": chosen, "cancelled": cancelled})
            elif parsed.path == "/api/workspace/link-folder":
                chat = self.app.get_chat(str(data.get("chat_id") or ""))
                if not chat: raise ValueError("Conversation not found.")
                if data.get("approved") is not True: raise ValueError("Folder linking requires explicit approval.")
                raw_path = str(data.get("path") or "").strip()
                if not Path(raw_path).expanduser().is_absolute(): raise ValueError("Choose an absolute folder path.")
                raw_candidate = Path(raw_path).expanduser()
                if raw_candidate.is_symlink(): raise ValueError("Symbolic-link folders cannot be linked.")
                folder = self.app.resolve_agent_path(raw_path, allow_missing=False)
                home = Path.home().expanduser().resolve()
                if not folder.is_dir() or folder.is_symlink(): raise ValueError("Choose an existing, non-symbolic-link folder.")
                if folder == Path(folder.anchor) or folder == home:
                    raise ValueError("Link a specific project folder, not the entire disk or your whole home directory.")
                chat["linked_folder"] = str(folder)
                chat["updated"] = time.time(); self.app.save_chats()
                self._json({"ok": True, "linked_folder": str(folder)})
            elif parsed.path == "/api/workspace/unlink-folder":
                chat = self.app.get_chat(str(data.get("chat_id") or ""))
                if not chat: raise ValueError("Conversation not found.")
                if data.get("approved") is not True: raise ValueError("Unlinking requires confirmation.")
                chat["linked_folder"] = ""; chat["updated"] = time.time(); self.app.save_chats()
                self._json({"ok": True, "linked_folder": ""})
            elif parsed.path == "/api/chats":
                initial = data.get("initial_message")
                if isinstance(initial, dict):
                    message_id = str(initial.get("id") or "").strip()
                    content = str(initial.get("content") or "").strip()
                    if not message_id or len(message_id) > 100 or not content or len(content) > 100000:
                        raise ValueError("Enter a valid user message before sending.")
                chat = self.app.create_chat(initial_message=initial if isinstance(initial, dict) else None)
                if data.get("effort") in EFFORT_INSTRUCTIONS:
                    chat["effort"] = data["effort"]
                self.app.save_chats()
                self._json({"id": chat["id"]})
            elif parsed.path == "/api/chats/bulk-delete":
                ids = data.get("ids") if isinstance(data.get("ids"), list) else []
                valid_ids = {str(value) for value in ids if re.fullmatch(r"[0-9a-fA-F]{32}", str(value))}
                if not valid_ids:
                    raise ValueError("Select at least one conversation to delete.")
                for stale_id in valid_ids:
                    self.app.agent_manager.stop(stale_id)
                with self.app.lock:
                    before = len(self.app.chats)
                    self.app.chats = [chat for chat in self.app.chats if chat.get("id") not in valid_ids]
                    deleted = before - len(self.app.chats)
                    self.app.save_chats()
                for chat_id in valid_ids:
                    shutil.rmtree(self.app.chat_workspace(chat_id, create=False), ignore_errors=True)
                    shutil.rmtree(CONFIG_DIR / "web_envs" / chat_id, ignore_errors=True)
                    self.app.delete_trace(chat_id)
                self._json({"ok": True, "deleted": deleted})
            elif parsed.path.startswith("/api/chats/"):
                chat_id = unquote(parsed.path.rsplit("/", 1)[-1])
                chat = self.app.get_chat(chat_id)
                if not chat:
                    self._json({"error": "Conversation not found."}, 404)
                    return
                if data.get("delete"):
                    self.app.agent_manager.stop(chat_id)
                    with self.app.lock:
                        self.app.chats = [item for item in self.app.chats if item.get("id") != chat_id]
                        self.app.save_chats()
                    workspace = self.app.chat_workspace(chat_id, create=False)
                    shutil.rmtree(workspace, ignore_errors=True)
                    env_dir = CONFIG_DIR / "web_envs" / chat_id
                    shutil.rmtree(env_dir, ignore_errors=True)
                    self.app.delete_trace(chat_id)
                    self._json({"ok": True})
                elif "rename" in data:
                    title = re.sub(r"\s+", " ", str(data.get("rename") or "")).strip()
                    if not title or len(title) > 100:
                        raise ValueError("Chat titles must contain 1–100 characters.")
                    chat["title"] = title
                    chat["updated"] = time.time()
                    self.app.save_chats()
                    self._json({"ok": True, "title": title})
                elif isinstance(data.get("append_user_message"), dict):
                    incoming = data["append_user_message"]
                    message_id = str(incoming.get("id") or "").strip()
                    content = str(incoming.get("content") or "").strip()
                    if not message_id or len(message_id) > 100 or not content or len(content) > 100000:
                        raise ValueError("Enter a valid user message before sending.")
                    with self.app.lock:
                        if not any(item.get("message_id") == message_id for item in chat.get("messages", [])):
                            chat.setdefault("messages", []).append({"role": "user", "content": content, "message_id": message_id, "ts": round(time.time(), 3)})
                            chat["effort"] = incoming.get("effort") if incoming.get("effort") in EFFORT_INSTRUCTIONS else chat.get("effort", "thinking")
                            if incoming.get("route"):
                                chat["route"] = str(incoming.get("route"))
                            chat["updated"] = time.time()
                            self.app.save_chats()
                    self._json({"ok": True, "message_id": message_id})
                elif "pin" in data:
                    chat["pinned"] = bool(data.get("pin"))
                    chat["updated"] = time.time()
                    self.app.save_chats()
                    self._json({"ok": True, "pinned": chat["pinned"]})
                elif data.get("clear"):
                    chat["messages"] = []
                    if not notebook.is_notebook(chat):
                        chat["title"] = "New conversation"
                    chat["updated"] = time.time()
                    self.app.reset_chat_workspace(chat_id)
                    self.app.save_chats()
                    self._json({"ok": True})
                else:
                    self._json({"error": "Unsupported operation."}, 400)
            elif parsed.path == "/api/context/import":
                chat = self.app.get_chat(str(data.get("chat_id") or ""))
                if not chat:
                    raise ValueError("Conversation not found.")
                result = self.app.import_context(data.get("chat_id"), data.get("selected_files"), data.get("selected_folders"), data.get("uploads"))
                self._json(result)
            elif parsed.path == "/api/agent/file/read":
                chat = self.app.get_chat(str(data.get("chat_id") or ""))
                if not chat:
                    raise ValueError("Conversation not found.")
                target = self.app.resolve_agent_path(data.get("path"), allow_missing=False)
                content = self.app.read_agent_file(str(target))
                self._json({"path": str(target), "content": content})
            elif parsed.path in ("/api/agent/file/write", "/api/file/write", "/api/agent/command/run", "/api/command/run"):
                raise ValueError("Direct mutation endpoints are disabled. Commands and file changes must be approved inline in the chat Activity timeline.")


            elif parsed.path == "/api/artifact/open":
                self._json(self.app.open_preview_file(str(data.get("chat_id") or ""), data.get("area"), data.get("path"),
                                                      include_text=data.get("include_text", True) is not False))
            elif parsed.path == "/api/artifact/preview":
                self._json(self.app.stage_preview(str(data.get("chat_id") or ""), data.get("name"), data.get("content")))
            elif parsed.path == "/api/artifact/run":
                if data.get("approved") is not True:
                    raise ValueError("Running a file requires explicit approval from the Run button.")
                self._json(self.app.run_python_artifact(str(data.get("chat_id") or ""), data.get("name"), path=data.get("path") or None,
                                                        content=data.get("content") if isinstance(data.get("content"), str) else None,
                                                        area=data.get("area") or "work"))
            elif parsed.path == "/api/download":
                job = self.app.start_download(data.get("model"), data.get("source"))
                self._json({"job": job}, 202)
            elif parsed.path == "/api/agent/send":
                self._agent_send(data)
            elif parsed.path == "/api/agent/stop":
                self._json(self.app.agent_manager.stop(str(data.get("chat_id") or "")))
            elif parsed.path == "/api/agent/mode":
                self._json(self.app.agent_manager.set_continuous(str(data.get("chat_id") or ""), bool(data.get("continuous"))))
            elif parsed.path == "/api/chat":
                self._chat(data)
            else:
                self._json({"error": "Not found."}, 404)
        except Exception as exc:
            if parsed.path != "/api/chat":
                self.app.trace(data.get("chat_id"), "api.error", path=parsed.path, error=exc)
            try:
                self._json({"error": str(exc)}, 400)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _serve_preview(self, parsed):
        if not self._host_ok():
            self.send_error(403)
            return
        pieces = parsed.path.split("/", 3)
        if len(pieces) < 4 or not pieces[2]:
            self.send_error(404)
            return
        cap, rest = pieces[2], unquote(pieces[3])
        now = time.time()
        with self.app.preview_lock:
            entry = self.app.preview_caps.get(cap)
            if entry and entry["expires"] >= now:
                entry["expires"] = now + PREVIEW_CAP_TTL
                root = entry["root"]
            else:
                root = None
        if root is None:
            self.send_error(404)
            return
        try:
            parts = [part for part in rest.replace("\\", "/").split("/") if part not in ("", ".")]
            if not parts or any(part == ".." or part.startswith(".") for part in parts) \
                    or any(part.lower() in PREVIEW_BLOCKED_DIRS for part in parts[:-1]) or KurtWebApp._skip_context_name(parts[-1]):
                self.send_error(404)
                return
            current = root
            for part in parts:
                current = current / part
                if current.is_symlink():
                    self.send_error(404)
                    return
            target = current.resolve(strict=True)
            target.relative_to(root)
            if not target.is_file():
                self.send_error(404)
                return
            size = target.stat().st_size
            if size > PREVIEW_MAX_SERVE:
                self.send_error(413)
                return
            mime = preview_mime(target.name)
            base_mime = mime.split(";")[0]
            if base_mime in ("text/html", "application/xhtml+xml"):
                csp = PREVIEW_HTML_CSP
            elif base_mime == "application/pdf":
                csp = "frame-ancestors 'self'"
            else:
                csp = "sandbox; default-src 'none'; frame-ancestors 'self'"
            start, end, status = 0, max(0, size - 1), 200
            range_header = self.headers.get("Range", "").strip()
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header) if range_header else None
            if match and size and (match.group(1) or match.group(2)):
                if match.group(1):
                    start = int(match.group(1))
                    end = int(match.group(2)) if match.group(2) else size - 1
                else:
                    start = max(0, size - int(match.group(2)))
                    end = size - 1
                if start >= size or end < start:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */{}".format(size))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                end = min(end, size - 1)
                status = 206
            length = (end - start + 1) if size else 0
            source = target.open("rb")
        except (OSError, ValueError):
            self.send_error(404)
            return
        try:
            with source:
                self.send_response(status)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", csp)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Disposition", "inline")
                if status == 206:
                    self.send_header("Content-Range", "bytes {}-{}/{}".format(start, end, size))
                self.end_headers()
                source.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = source.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return