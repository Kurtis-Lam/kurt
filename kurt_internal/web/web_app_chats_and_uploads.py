"""KurtWebApp methods for attached files, chat creation and lookup, notebooks, agent routing and model downloads."""

import kurt_web as _web_core
globals().update({name: value for name, value in vars(_web_core).items() if not name.startswith("__")})

class KurtWebAppChatsAndUploads:
    def context_image_parts(self, chat_id, max_images=6, max_total_bytes=16 * 1024 * 1024):
        """Return vision input blocks for explicitly uploaded images in this chat."""
        root = self.chat_workspace(chat_id, create=False)
        parts, used, omitted = [], 0, 0
        for item in self.context_file_list(chat_id):
            if not item.get("image"):
                continue
            path = self.resolve_chat_path(root, item["path"])
            size = path.stat().st_size
            mime = item.get("type") or mimetypes.guess_type(path.name)[0] or "image/png"
            if len(parts) >= max_images or size > 10 * 1024 * 1024 or used + size > max_total_bytes or mime not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
                omitted += 1
                continue
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            parts.append({"type": "image_url", "image_url": {"url": "data:{};base64,{}".format(mime, encoded)}})
            used += size
        note = "{} uploaded image(s) sent to this model as visual input.".format(len(parts))
        if omitted:
            note += " {} additional image(s) remain in the temporary workspace but were omitted due to size/count limits.".format(omitted)
        return parts, note

    def context_file_list(self, chat_id):
        root = self.chat_workspace(chat_id, create=False)
        items = []
        if not root.is_dir():
            return items
        for current, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if not self._skip_context_dir(d) and d not in ('.kurt_imports', '.kurt_inputs'))
            for name in sorted(files):
                if self._skip_context_name(name) or name == '.DS_Store':
                    continue
                path = Path(current) / name
                if path.is_symlink() or '.kurt_imports' in path.parts or '.kurt_inputs' in path.parts:
                    continue
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                mime_type = mimetypes.guess_type(name)[0] or 'application/octet-stream'
                items.append({
                    'path': path.relative_to(root).as_posix(), 'name': name,
                    'size': size, 'type': mime_type, 'image': mime_type.startswith('image/'),
                    'archive': path.suffix.lower() == '.zip',
                })
        return items

    @staticmethod
    def _uploads_manifest(workspace):
        return Path(workspace) / '.kurt_imports' / 'uploads.json'

    def _read_uploads(self, workspace):
        try:
            data = json.loads(self._uploads_manifest(workspace).read_text(encoding='utf-8'))
            return [str(item) for item in data if isinstance(item, str)] if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _record_uploads(self, workspace, rels):
        rels = [str(item) for item in rels if item]
        if not rels:
            return
        merged = self._read_uploads(workspace)
        for item in rels:
            if item not in merged:
                merged.append(item)
        manifest = self._uploads_manifest(workspace)
        try:
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(json.dumps(merged[-5000:]), encoding='utf-8')
        except OSError:
            pass

    def chat_files(self, chat_id):
        """Everything in a chat's workspace, split into files the user uploaded and files Kurt created."""
        chat = self.get_chat(chat_id)
        if not chat:
            raise ValueError('Conversation not found.')
        workspace = self.chat_workspace(chat_id, create=False)
        recorded = self._read_uploads(workspace)
        exact = {item for item in recorded if not item.endswith('/')}
        prefixes = [item for item in recorded if item.endswith('/')]

        def is_upload(rel):
            return rel in exact or any(rel.startswith(prefix) for prefix in prefixes)

        try:
            created_at = float(chat.get('created') or 0)
        except (TypeError, ValueError):
            created_at = 0.0
        uploaded, created, seen = [], [], set()

        def describe(root, rel, area):
            try:
                stat = (Path(root) / rel).stat()
            except OSError:
                return None
            return {'name': Path(rel).name, 'path': rel, 'area': area, 'size': stat.st_size, 'modified': stat.st_mtime,
                    'mime': preview_mime(Path(rel).name).split(';')[0]}

        if workspace.is_dir():
            for rel in sorted(self._snapshot_outputs(workspace, limit=2000)):
                if rel.startswith('.kurt') or rel.split('/')[0] in ('web_envs',):
                    continue
                if is_upload(rel):
                    row = describe(workspace, rel, 'private')
                    if row:
                        uploaded.append(row)
                        seen.add(('private', rel))
        try:
            work_root = self.chat_work_root(chat_id, create=False)
        except (ValueError, OSError):
            work_root = workspace
        if Path(work_root).is_dir():
            area = 'work'
            for rel in sorted(self._snapshot_outputs(work_root, limit=2000)):
                if rel.startswith('.kurt') or (Path(work_root) == workspace and is_upload(rel)):
                    continue
                row = describe(work_root, rel, area)
                if not row:
                    continue
                # Files unpacked from an upload keep their old timestamps; anything newer than the chat was made during it.
                if created_at and row['modified'] + 1 < created_at:
                    continue
                created.append(row)
        created.sort(key=lambda row: row['modified'], reverse=True)
        uploaded.sort(key=lambda row: row['name'].lower())
        return {'uploaded': uploaded[:500], 'created': created[:500]}

    def reset_chat_workspace(self, chat_id):
        root = self.chat_workspace(chat_id)
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True, exist_ok=True)

    def workspace_archive(self, chat_id):
        root = self.chat_workspace(chat_id)
        buffer = io.BytesIO()
        total = 0
        with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for current, dirs, names in os.walk(root, followlinks=False):
                dirs[:] = [d for d in dirs if d not in ('.tmp', '.home') and not (Path(current) / d).is_symlink()]
                for name in sorted(names):
                    path = Path(current) / name
                    if path.is_symlink():
                        continue
                    total += path.stat().st_size
                    if total > 100 * 1024 * 1024:
                        raise ValueError('The temporary workspace is too large to export (100 MB maximum).')
                    archive.write(path, path.relative_to(root).as_posix())
        return buffer.getvalue()

    def create_chat(self, initial_message=None):
        now = time.time()
        chat = {
            "id": uuid.uuid4().hex, "title": "New conversation", "model": K.MODEL,
            "effort": "thinking" if self.settings.get("default_effort") == "flash" else self.settings.get("default_effort", "thinking"),
            "linked_folder": "",
            "route": self.settings.get("default_route", ""),
            "pinned": False, "created": now, "updated": now, "messages": [],
        }
        if isinstance(initial_message, dict):
            content = str(initial_message.get("content") or "").strip()
            message_id = str(initial_message.get("id") or "").strip()
            if content and message_id:
                chat["messages"].append({"role": "user", "content": content, "message_id": message_id, "ts": round(now, 3)})
                chat["effort"] = initial_message.get("effort") if initial_message.get("effort") in EFFORT_INSTRUCTIONS else chat["effort"]
                if initial_message.get("route"):
                    chat["route"] = str(initial_message.get("route"))
                chat["updated"] = now
        with self.lock:
            self.chats.insert(0, chat)
            self.save_chats()
        return chat

    def create_notebook(self, name, notes=None):
        name = notebook.clean_name(name)
        chat = self.create_chat()
        with self.lock:
            chat["title"] = name
            chat["notebook"] = notebook.new_state()
            if notes:
                chat["notebook"]["notes"] = list(notes)
            self.save_chats()
        return chat

    def migrate_legacy_notebook(self):
        notes = notebook.legacy_notes()
        if not notes:
            return
        now = time.time()
        self.chats.append({
            "id": uuid.uuid4().hex, "title": "Notebook", "model": K.MODEL, "effort": "thinking",
            "linked_folder": "", "route": self.settings.get("default_route", ""), "pinned": False,
            "created": now, "updated": now, "messages": [], "notebook": {"notes": notes},
        })
        notebook.retire_legacy_file()

    def _agent_gate_acquire(self):
        self._agent_saved_keys = list(K.PROVIDER_KEYS)

    def _agent_gate_release(self):
        K.PROVIDER_KEYS[:] = self._agent_saved_keys

    def agent_apply_route(self, candidate):
        model = candidate["model"]
        original = self._agent_saved_keys
        if K.MODEL != model:
            self.set_model(model)
        candidate_keys = candidate.get("provider_keys")
        K.PROVIDER_KEYS[:] = original
        if candidate_keys is not None:
            K.PROVIDER_KEYS[:] = list(candidate_keys)
        elif candidate.get("key_id"):
            selected = next((item for item in original if str(item.get("id")) == str(candidate["key_id"])), None)
            if selected is None:
                raise ValueError("The selected API key is no longer available.")
            K.PROVIDER_KEYS[:] = [selected]
        return model

    def agent_stream(self, candidate, messages, max_tokens=4096, think=True, temperature=0.2):
        with self._agent_apply_lock:
            model = self.agent_apply_route(candidate)
            stream = K.stream_chat(
                messages, model=model, think=think, temperature=temperature,
                max_tokens=max_tokens, reasoning_effort="medium",
            )
        try:
            for kind, chunk in stream:
                kind_name = str(kind or "").strip().lower().replace("-", "_")
                if kind_name in MODEL_RATIONALE_KINDS or kind_name in THINKING_KINDS:
                    yield "reasoning", chunk
                elif kind_name == "content":
                    yield "content", chunk if isinstance(chunk, str) else str(chunk)
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

    def get_chat(self, chat_id):
        with self.lock:
            chat = next((item for item in self.chats if item.get("id") == chat_id), None)
            if chat:
                chat.setdefault("linked_folder", "")
            return chat

    def start_download(self, model, source="auto"):
        model = str(model or "").strip()
        if not model or len(model) > 300 or any(ch.isspace() for ch in model):
            raise ValueError("Enter a model ID, for example qwen2.5-coder:7b or a Hugging Face repository such as user/repo.")
        model = normalize_download_id(model, source)
        with self.lock:
            if self.download_job and self.download_job.get("state") in ("queued", "running"):
                raise ValueError("A model download is already running.")
            job = {"id": uuid.uuid4().hex, "model": model, "state": "queued", "completed": 0,
                   "total": 0, "status": "Queued", "human": "Starting", "error": "", "started": time.time()}
            self.download_job = job
        self.download_thread = threading.Thread(target=self._download_worker, args=(job,), daemon=True)
        self.download_thread.start()
        return dict(job)

    def _download_worker(self, job):
        try:
            if not K.ollama_up() and not K.ensure_ollama():
                raise RuntimeError("Ollama is not available. Install Ollama and start it before downloading models.")
            with self.lock:
                job["state"] = "running"
            request = urllib.request.Request(
                K.HOST + "/api/pull",
                data=json.dumps({"model": job["model"], "stream": True}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=1800) as response:
                for raw in response:
                    if not raw.strip():
                        continue
                    event = json.loads(raw.decode("utf-8", "replace"))
                    if event.get("error"):
                        raise RuntimeError(str(event["error"]))
                    total = int(event.get("total") or 0)
                    completed = int(event.get("completed") or 0)
                    with self.lock:
                        job["status"] = str(event.get("status") or "Downloading")
                        job["total"] = total
                        job["completed"] = completed
                        job["human"] = K.fmt_bytes(completed) + (" / " + K.fmt_bytes(total) if total else "")
            with self.lock:
                self.invalidate_installed_models()
                job["state"] = "done"
                job["status"] = "Complete"
                job["completed"] = job.get("total") or job.get("completed")
                job["human"] = "Model installed"
                job["finished"] = time.time()
        except Exception as exc:
            with self.lock:
                job["state"] = "error"
                job["error"] = str(exc)
                job["finished"] = time.time()