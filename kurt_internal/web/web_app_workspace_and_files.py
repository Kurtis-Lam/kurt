"""KurtWebApp methods for usage and time context, chat workspaces, local path resolution, approved file writes and deletions, and ZIP handling."""

import kurt_web as _web_core
globals().update({name: value for name, value in vars(_web_core).items() if not name.startswith("__")})

class KurtWebAppWorkspaceAndFiles:
    def usage_summary(self):
        with self.usage_lock:
            records = _load_json(USAGE_FILE, [])
        now = time.time()
        midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
        totals = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "estimated_requests": 0}
        windows = {
            "today": midnight, "week": midnight - 6 * 86400, "month": midnight - 29 * 86400,
        }
        by_window = {name: {"requests": 0, "input_tokens": 0, "output_tokens": 0} for name in windows}
        by_model = {}
        by_day = {}
        for item in records:
            if not isinstance(item, dict):
                continue
            ts = float(item.get("ts") or 0)
            tin = int(item.get("input_tokens") or 0)
            tout = int(item.get("output_tokens") or 0)
            totals["requests"] += 1
            totals["input_tokens"] += tin
            totals["output_tokens"] += tout
            if item.get("estimated"):
                totals["estimated_requests"] += 1
            for name, start in windows.items():
                if ts >= start:
                    bucket = by_window[name]
                    bucket["requests"] += 1
                    bucket["input_tokens"] += tin
                    bucket["output_tokens"] += tout
            model = str(item.get("model") or "unknown")
            row = by_model.setdefault(model, {"model": model, "requests": 0, "input_tokens": 0, "output_tokens": 0})
            row["requests"] += 1
            row["input_tokens"] += tin
            row["output_tokens"] += tout
            if ts >= windows["month"]:
                day = time.strftime("%Y-%m-%d", time.localtime(ts))
                drow = by_day.setdefault(day, {"day": day, "requests": 0, "input_tokens": 0, "output_tokens": 0})
                drow["requests"] += 1
                drow["input_tokens"] += tin
                drow["output_tokens"] += tout
        models = []
        for row in sorted(by_model.values(), key=lambda r: r["input_tokens"] + r["output_tokens"], reverse=True)[:25]:
            label = row["model"]
            remote = K.get_remote_model(label)
            if remote:
                label = str(remote.get("label") or remote.get("model") or label)
            models.append({**row, "label": label})
        days = [by_day[key] for key in sorted(by_day)][-30:]
        return {
            "totals": totals, "windows": by_window, "models": models, "days": days,
            "records": len(records), "first_ts": records[0].get("ts") if records and isinstance(records[0], dict) else None,
        }

    def refresh_ip_info(self, force=False):
        """Look up the public IP in a background thread so a chat request never waits for the network."""
        if not self.settings.get("share_location", True):
            return
        with self.ip_lock:
            age = time.time() - self.ip_info_ts
            ttl = IP_INFO_TTL if self.ip_info else IP_INFO_RETRY
            if self.ip_fetching or (self.ip_attempted and not force and age < ttl):
                return
            self.ip_fetching = True

        def work():
            info = {}
            try:
                info = _fetch_ip_info()
            except Exception:
                info = {}
            with self.ip_lock:
                if info:
                    self.ip_info = info
                self.ip_info_ts = time.time()
                self.ip_attempted = True
                self.ip_fetching = False

        threading.Thread(target=work, name="kurt-ip-info", daemon=True).start()

    def time_context_text(self, include_location=True):
        """Today's date, the user's local time and, when allowed, their IP and approximate location, for the system prompt."""
        now = datetime.datetime.now().astimezone()
        offset = now.strftime("%z")
        offset = "{}:{}".format(offset[:3], offset[3:]) if len(offset) == 5 else offset
        lines = ["", "CURRENT DATE AND TIME (read from the user's computer clock when this message was sent): {}, {} {} {}, {} (UTC{}, {}). ISO: {}. "
                     "Use this as the real current date and time. Never assume the date or year from your training data. "
                     "When the user says today, now, tonight, tomorrow or this week, they mean relative to this moment in their timezone.".format(
                         now.strftime("%A"), now.day, now.strftime("%B"), now.year, now.strftime("%H:%M:%S"), offset, now.tzname() or "local time",
                         now.isoformat(timespec="seconds"))]
        if not include_location:
            return "\n".join(lines)
        if not self.settings.get("share_location", True):
            lines.append("USER LOCATION: the user turned off IP location in Settings, so Kurt does not know their IP address or where they are. "
                         "If it matters, ask them. Their timezone above still comes from their computer clock.")
            return "\n".join(lines)
        self.refresh_ip_info()
        with self.ip_lock:
            info = dict(self.ip_info)
            attempted, fetching = self.ip_attempted, self.ip_fetching
        if info:
            place = ", ".join(part for part in (info.get("city"), info.get("region"), info.get("country")) if part) or "unknown place"
            detail = "public IP address {}; approximate location {}".format(info["ip"], place)
            if info.get("timezone"):
                detail += "; IP timezone {}".format(info["timezone"])
            if info.get("org"):
                detail += "; network {}".format(info["org"])
            lines.append("USER LOCATION (approximate, looked up from the user's public IP address via {}; it can be wrong or point at the ISP or a VPN): {}. "
                         "Use it for location-relevant questions such as weather, local events, nearby places, currency or local time elsewhere, "
                         "and tell the user their IP and location plainly when they ask. Do not bring it up unprompted.".format(info.get("source") or "a lookup service", detail))
        elif fetching or not attempted:
            lines.append("USER LOCATION: the IP lookup is still running, so the location is not known yet. Say so if asked, or ask the user where they are.")
        else:
            lines.append("USER LOCATION: the IP lookup failed (the computer may be offline or the lookup service blocked). Say so if asked, or ask the user where they are.")
        return "\n".join(lines)

    def usage_context_text(self, chat_id=None):
        """Compact, model-readable token usage report (the same data as Settings > Usage) for the system prompt."""
        try:
            summary = self.usage_summary()
            with self.usage_lock:
                records = _load_json(USAGE_FILE, [])
        except Exception:
            return ""

        def fmt(bucket):
            tin, tout = int(bucket.get("input_tokens") or 0), int(bucket.get("output_tokens") or 0)
            return "{:,} total ({:,} input + {:,} output) over {:,} request(s)".format(tin + tout, tin, tout, int(bucket.get("requests") or 0))

        lines = ["", "TOKEN USAGE (recorded by Kurt on this computer; the same numbers as Settings > Usage). "
                     "When the user asks how many tokens they have spent or used, answer from these figures and give the exact numbers. "
                     "They cover finished requests only, so the reply being written right now is not included. "
                     "Kurt records tokens, not money: never invent a price or a cost."]
        if not summary.get("records"):
            lines.append("- No usage has been recorded yet.")
            return "\n".join(lines)
        mine = {"requests": 0, "input_tokens": 0, "output_tokens": 0}
        for item in records:
            if isinstance(item, dict) and chat_id and str(item.get("chat_id") or "") == str(chat_id):
                mine["requests"] += 1
                mine["input_tokens"] += int(item.get("input_tokens") or 0)
                mine["output_tokens"] += int(item.get("output_tokens") or 0)
        if chat_id:
            lines.append("- This chat so far: " + (fmt(mine) if mine["requests"] else "nothing recorded yet"))
        windows = summary.get("windows") or {}
        lines.append("- Today: " + fmt(windows.get("today") or {}))
        lines.append("- Last 7 days: " + fmt(windows.get("week") or {}))
        lines.append("- Last 30 days: " + fmt(windows.get("month") or {}))
        totals = summary.get("totals") or {}
        first = summary.get("first_ts")
        since = " since " + time.strftime("%Y-%m-%d", time.localtime(float(first))) if first else ""
        lines.append("- All time{}: {}".format(since, fmt(totals)))
        models = summary.get("models") or []
        if models:
            lines.append("- By model: " + "; ".join("{} {:,} tokens ({:,} request(s))".format(
                row.get("label") or row.get("model"), int(row.get("input_tokens") or 0) + int(row.get("output_tokens") or 0),
                int(row.get("requests") or 0)) for row in models[:6]))
        estimated = int(totals.get("estimated_requests") or 0)
        if estimated:
            lines.append("- {:,} of {:,} recorded request(s) have token counts estimated by Kurt (about 4 characters per token) because the provider did not report them.".format(
                estimated, int(totals.get("requests") or 0)))
        lines.append("- Usage history keeps at most the last {:,} requests.".format(MAX_USAGE_RECORDS))
        return "\n".join(lines)

    def reset_usage(self):
        with self.usage_lock:
            _atomic_json(USAGE_FILE, [])

    def workspace(self):
        root = Path(self.settings.get("project_root") or Path.cwd()).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise ValueError("The configured workspace directory does not exist.")
        return root

    def resolve_workspace_path(self, relative, allow_missing=True):
        root = self.workspace()
        raw = str(relative or "").strip()
        if not raw or Path(raw).is_absolute():
            raise ValueError("Use a non-empty path relative to the workspace.")
        candidate = (root / raw).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            raise ValueError("That path is outside the workspace.")
        if not allow_missing and not candidate.is_file():
            raise ValueError("File not found in the workspace.")
        return candidate

    def project_access_root(self):
        root = self.workspace()
        home = Path.home().expanduser().resolve()
        if root == Path(root.anchor) or root == home or root in home.parents:
            raise ValueError("The legacy project-root setting requires a specific project folder, not the computer's system root or your entire home folder.")
        return root

    def resolve_project_access_path(self, relative, allow_root=False):
        rel = self._safe_context_relative(relative, allow_root=allow_root)
        if rel and self._skip_context_name(Path(rel).name):
            raise ValueError("This credential or secret file is protected from this legacy project browser.")
        root = self.project_access_root()
        candidate = root / rel if rel else root
        current = root
        for part in rel.split('/') if rel else ():
            current = current / part
            if current.is_symlink():
                raise ValueError("Symbolic links cannot be accessed by this legacy project browser.")
        resolved = candidate.resolve()
        resolved.relative_to(root)
        return resolved

    def read_project_file(self, relative):
        path = self.resolve_project_access_path(relative)
        if not path.is_file() or path.is_symlink() or self._skip_context_name(path.name):
            raise ValueError("That file is unavailable for this legacy project browser.")
        if path.stat().st_size > 1_000_000:
            raise ValueError("That file is larger than the 1 MB per-read limit. Read a smaller file or split it first.")
        raw = path.read_bytes()
        if b"\x00" in raw[:4096]:
            raise ValueError("That file appears to be binary and cannot be read as text.")
        try:
            content = raw.decode("utf-8")
        except UnicodeError as exc:
            raise ValueError("That file is not valid UTF-8 text and cannot be read as text.") from exc
        return content

    def list_project_directory(self, relative=""):
        path = self.resolve_project_access_path(relative, allow_root=True)
        if not path.is_dir():
            raise ValueError("That project path is not a directory.")
        items = []
        for item in sorted(path.iterdir(), key=lambda entry: (not entry.is_dir(), entry.name.lower())):
            if item.is_symlink() or self._skip_context_name(item.name):
                continue
            if item.is_dir() and self._skip_context_dir(item.name):
                continue
            if not item.is_dir() and not item.is_file():
                continue
            try:
                size = item.stat().st_size if item.is_file() else 0
            except OSError:
                continue
            items.append({
                "name": item.name,
                "path": item.relative_to(self.workspace()).as_posix(),
                "directory": item.is_dir(),
                "size": size,
            })
            if len(items) >= 500:
                items.append({"name": "… listing truncated at 500 entries …", "path": "", "directory": False, "size": 0})
                break
        return items

    def installed_local_models(self, max_age=4.0):
        now = time.monotonic()
        with self._installed_lock:
            cached = self._installed_cache
            if cached is not None and now - cached[0] < max_age:
                return cached[1]
            try:
                items = list(K.installed_models()) if K.ollama_up() else []
            except Exception:
                items = []
            self._installed_cache = (time.monotonic(), items)
            return items

    def invalidate_installed_models(self):
        with self._installed_lock:
            self._installed_cache = None

    def list_models(self):
        models = []
        try:
            for item in self.installed_local_models():
                models.append({
                    "ref": item["name"], "name": item["name"], "label": item["name"],
                    "provider": "Ollama", "provider_id": None, "key_group": None,
                    "type": "local", "size": item.get("size"),
                    "current": item["name"] == K.MODEL,
                })
        except Exception:
            pass
        for item in K.REMOTE_MODELS:
            ref = K.remote_model_ref(item)
            models.append({
                "ref": ref, "name": item.get("model"), "label": item.get("label") or item.get("model"),
                "provider": K.provider_label(item.get("provider")),
                "provider_id": str(item.get("provider") or "").lower(),
                "key_group": str(item.get("key_group") or "default"), "type": "remote",
                "current": ref == K.MODEL,
            })
        models.sort(key=lambda item: (not item["current"], item["provider"].lower(), item["label"].lower()))
        if K.MODEL and not any(item["ref"] == K.MODEL for item in models):
            remote = K.get_remote_model(K.MODEL)
            if remote:
                models.insert(0, {"ref": K.MODEL, "name": remote.get("model"), "label": remote.get("label") or remote.get("model"), "provider": K.provider_label(remote.get("provider")), "provider_id": str(remote.get("provider") or "").lower(), "key_group": str(remote.get("key_group") or "default"), "type": "remote", "current": True})
        return models

    def set_model(self, model):
        known = any(item["ref"] == model for item in self.list_models())
        if not known:
            # Allow a model name already installed by Ollama even if the tags refresh raced.
            known = bool(K.get_remote_model(model)) or any(K.same_model(item["name"], model) for item in K.installed_models())
        if not known:
            raise ValueError("Select a configured remote model or an installed local model first.")
        K.MODEL = K.SAVED_MODEL = model
        K.save_config()
        self.settings["model"] = model
        self.save_settings()

    def sanitized_keys(self):
        return [{
            "id": item.get("id"), "provider": item.get("provider"),
            "label": item.get("label") or "Account",
            "masked": K.mask_key(item.get("value")), "created_at": item.get("created_at"),
        } for item in K.PROVIDER_KEYS]

    def editable_system_prompt(self):
        root = self.workspace()
        custom = str(self.settings.get("system_prompt") or "").strip()
        return custom or (K.SYSTEM.replace("{cwd}", str(root)) + WEB_INSTRUCTIONS)

    def chat_workspace(self, chat_id, create=True):
        chat_id = str(chat_id or '')
        if not re.fullmatch(r'[0-9a-fA-F]{32}', chat_id):
            raise ValueError('Invalid conversation workspace ID.')
        base = (CONFIG_DIR / 'web_workspaces').resolve()
        root = (base / chat_id).resolve()
        root.relative_to(base)
        if create:
            root.mkdir(parents=True, exist_ok=True)
            try:
                root.chmod(0o700)
            except OSError:
                pass
        return root

    def chat_work_root(self, chat_id, create=True):
        chat = self.get_chat(chat_id)
        linked = str((chat or {}).get("linked_folder") or "").strip()
        if linked:
            raw_root = Path(linked).expanduser()
            if raw_root.is_symlink():
                raise ValueError("The linked session folder was replaced by a symbolic link. Re-link the folder before continuing.")
            root = self.resolve_agent_path(linked, allow_missing=False)
            if not root.is_dir():
                raise ValueError("The linked session folder is no longer available.")
            return root
        return self.chat_workspace(chat_id, create=create)

    def resolve_working_path(self, chat_id, value, allow_missing=True):
        raw = str(value or "").strip()
        if not raw:
            raise ValueError("A file path is required.")
        candidate = Path(raw).expanduser()
        root = self.chat_work_root(chat_id).resolve()
        if candidate.is_absolute():
            lexical = Path(os.path.abspath(str(candidate)))
            try:
                relative = lexical.relative_to(root)
            except ValueError:
                if lexical.is_symlink():
                    raise ValueError("Symbolic-link paths cannot be modified.")
                return lexical.resolve(strict=not allow_missing)
            current = root
            for part in relative.parts:
                current = current / part
                if current.is_symlink():
                    raise ValueError("Symbolic-link paths cannot be modified.")
            resolved = lexical.resolve(strict=not allow_missing)
            resolved.relative_to(root)
            return resolved
        rel = self._safe_write_relative(raw)
        current = root
        for part in rel.split("/"):
            current = current / part
            if current.is_symlink():
                raise ValueError("Symbolic-link paths cannot be modified.")
        resolved = (root / rel).resolve(strict=False)
        resolved.relative_to(root)
        return resolved

    def resolve_user_read_path(self, chat_id, value):
        raw = str(value or "").strip()
        if not raw:
            raise ValueError("A file or directory path is required.")
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            working_candidate = self.chat_work_root(chat_id) / candidate
            if working_candidate.exists():
                candidate = working_candidate
            else:
                candidate = Path.home() / candidate
        return self.resolve_agent_path(str(candidate), allow_missing=False)

    def apply_approved_file(self, chat_id, target_path, content, expected_sha256, linked_root=""):
        chat = self.get_chat(chat_id)
        if not chat:
            raise ValueError("Conversation not found.")
        path = self.resolve_working_path(chat_id, target_path, allow_missing=True)
        if linked_root:
            active_link = str(chat.get("linked_folder") or "")
            if not active_link or Path(active_link).resolve() != Path(linked_root).resolve():
                raise ValueError("The linked folder changed after this proposal was prepared. Ask Kurt to prepare it again.")
        if path.exists() and (path.is_symlink() or not path.is_file()):
            raise ValueError("The approved target is no longer a regular file.")
        current_hash = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if current_hash != expected_sha256:
            raise ValueError("The target changed after Kurt prepared the proposal. Ask Kurt to re-read it and prepare a fresh change.")
        if len(str(content).encode("utf-8")) > 2_000_000:
            raise ValueError("The proposed file exceeds the 2 MB write limit.")
        validation = validate_content(path.name, content)
        if not validation.get("ok", False):
            raise ValueError(validation.get("message") or "The proposed file did not pass validation.")
        path.parent.mkdir(parents=True, exist_ok=True)
        # Re-resolve after creating parent directories to catch a symlink swap before replace.
        path = self.resolve_working_path(chat_id, target_path, allow_missing=True)
        if linked_root:
            active_link = str(chat.get("linked_folder") or "")
            if not active_link or Path(active_link).resolve() != Path(linked_root).resolve():
                raise ValueError("The linked folder changed after this proposal was prepared. Ask Kurt to prepare it again.")
        if path.exists() and (path.is_symlink() or not path.is_file()):
            raise ValueError("The approved target is no longer a regular file.")
        current_hash = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if current_hash != expected_sha256:
            raise ValueError("The target changed while the approved write was being prepared. Ask Kurt to review it again.")
        fd, temp_name = tempfile.mkstemp(prefix=".kurt-approved-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                handle.write(str(content))
            if path.exists(): shutil.copymode(path, temp_name)
            os.replace(temp_name, path)
        finally:
            try: os.unlink(temp_name)
            except OSError: pass
        return {"ok": True, "path": str(path), "message": "Saved " + str(path)}

    def prepare_file_deletion(self, chat_id, target_path):
        chat = self.get_chat(chat_id)
        if not chat:
            raise ValueError("Conversation not found.")
        raw = str(target_path or "").strip()
        if not raw:
            raise ValueError("A file path is required.")
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            if ".." in candidate.parts:
                raise ValueError("Relative deletion paths cannot move above the working folder.")
            working_root = self.chat_work_root(chat_id, create=False).resolve()
            working_candidate = working_root / candidate
            candidate = working_candidate if working_candidate.exists() else Path.home() / candidate
        if candidate.is_symlink():
            raise ValueError("Symbolic links cannot be deleted through the file action.")
        try:
            path = self.resolve_agent_path(str(candidate), allow_missing=False)
        except Exception as exc:
            raise ValueError("Could not resolve the local file: " + str(exc)) from exc
        if path.is_symlink() or not path.is_file():
            raise ValueError("Delete supports one existing regular file only; directories and symbolic links are not allowed.")
        if self._skip_context_name(path.name):
            raise ValueError("Credential, secret, and private-key files are protected from deletion.")
        protected_dirs = {
            ".git", ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".kurt",
        }
        if any(part.lower() in protected_dirs for part in path.parts):
            raise ValueError("Files inside protected system or credential directories cannot be deleted through this action.")
        protected_roots = []
        if os.name == "nt":
            for key in ("WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
                value = os.environ.get(key)
                if value:
                    protected_roots.append(Path(value).expanduser().resolve())
        else:
            protected_roots.extend(Path(value) for value in (
                "/System", "/Applications", "/Library", "/bin", "/sbin", "/etc",
                "/private/etc", "/usr", "/var", "/dev", "/proc", "/sys",
            ))
        for protected_root in protected_roots:
            try:
                path.relative_to(protected_root.resolve())
            except ValueError:
                continue
            raise ValueError("Files inside protected operating-system directories cannot be deleted through this action.")
        if not os.access(path.parent, os.W_OK | os.X_OK):
            raise ValueError("The current OS account does not have permission to remove this file from its folder.")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        stat_result = path.stat()
        return {
            "path": str(path),
            "sha256": digest.hexdigest(),
            "size": stat_result.st_size,
            "device": stat_result.st_dev,
            "inode": stat_result.st_ino,
            "linked_root": str(chat.get("linked_folder") or ""),
        }

    def delete_approved_file(self, chat_id, target_path, expected_sha256=None, linked_root=None,
                             expected_device=None, expected_inode=None):
        chat = self.get_chat(chat_id)
        if not chat:
            raise ValueError("Conversation not found.")
        if linked_root is not None:
            active_link = str(chat.get("linked_folder") or "")
            active_resolved = str(Path(active_link).expanduser().resolve()) if active_link else ""
            expected_link = str(Path(linked_root).expanduser().resolve()) if linked_root else ""
            if active_resolved != expected_link:
                raise ValueError("The session's linked folder changed after the deletion was reviewed. Review the file again before deleting it.")
        reviewed = self.prepare_file_deletion(chat_id, target_path)
        if expected_sha256 and not hmac.compare_digest(reviewed["sha256"], str(expected_sha256)):
            raise ValueError("The file changed after the deletion was reviewed. Review it again before deleting it.")
        path = Path(reviewed["path"])
        current = path.stat()
        if expected_device is not None and current.st_dev != int(expected_device):
            raise ValueError("The file was replaced after the deletion was reviewed. Review it again before deleting it.")
        if expected_inode is not None and current.st_ino != int(expected_inode):
            raise ValueError("The file was replaced after the deletion was reviewed. Review it again before deleting it.")
        path.unlink()
        return {"ok": True, "path": str(path), "message": "Deleted " + str(path)}

    @staticmethod
    def _safe_context_relative(value, allow_root=False):
        raw = str(value or '').replace('\\', '/').strip()
        if not raw and allow_root:
            return ''
        if not raw or raw.startswith('/') or re.match(r'^[A-Za-z]:', raw):
            raise ValueError('Context paths must be relative.')
        parts = [part for part in raw.split('/') if part not in ('', '.')]
        if not parts or any(part == '..' for part in parts):
            raise ValueError('Context path contains an invalid directory traversal.')
        if any(part.lower() in ({'.git', '.kurt', '.kurt_inputs', '__pycache__', 'node_modules', '.venv', 'venv', '.ssh', '.aws', '.azure', '.gnupg', '.kube', 'credentials', 'secrets', 'dist', 'build'} | {str(item).lower() for item in K.IGNORE_DIRS}) for part in parts):
            raise ValueError('This system or dependency directory is not imported into the chat workspace.')
        return '/'.join(parts)

    @staticmethod
    def _safe_write_relative(value):
        raw = str(value or '').replace('\\', '/').strip()
        if re.match(r'^[A-Za-z]:', raw):
            raise ValueError('Use an absolute path for files outside the working folder.')
        parts = [part for part in raw.split('/') if part not in ('', '.')]
        if not parts or any(part == '..' for part in parts):
            raise ValueError('Relative paths cannot move above the working folder; use an absolute path instead.')
        return '/'.join(parts)

    @staticmethod
    def _skip_context_name(name):
        low = str(name).lower()
        protected = {
            '.npmrc', '.pypirc', 'id_rsa', 'id_ed25519', 'credentials.json',
            'service-account.json', 'serviceaccount.json', 'secrets.json',
            'auth.json', 'token.json',
        }
        return low == '.env' or low.startswith('.env.') or low in protected or low.endswith(('.pem', '.p12', '.pfx', '.key')) or 'credentials' in low

    @staticmethod
    def _skip_context_dir(name):
        ignored = {str(item).lower() for item in K.IGNORE_DIRS} | {
            '.git', '.venv', 'venv', '__pycache__', 'node_modules', '.kurt',
            '.kurt_inputs', '.kurt_imports', '.tmp', '.home', '.ssh', '.aws', '.azure',
            '.gnupg', '.kube', 'dist', 'build',
        }
        return str(name).lower() in ignored

    def resolve_chat_path(self, root, relative):
        rel = self._safe_context_relative(relative)
        base = Path(root).resolve()
        candidate = (base / rel).resolve()
        candidate.relative_to(base)
        return candidate

    def _extract_zip_bytes(self, payload, destination):
        destination = Path(destination).resolve()
        total = 0
        count = 0
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            for info in archive.infolist():
                raw = info.filename.replace('\\', '/')
                if not raw or raw.endswith('/'):
                    continue
                rel = self._safe_context_relative(raw)
                if self._skip_context_name(Path(rel).name):
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    continue
                if info.file_size > 10 * 1024 * 1024:
                    raise ValueError('An archive contains a file larger than 10 MB.')
                total += info.file_size
                count += 1
                if total > 60 * 1024 * 1024 or count > 3000:
                    raise ValueError('The extracted archive is too large or contains too many files.')
                target = (destination / rel).resolve()
                target.relative_to(destination)
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                try:
                    with archive.open(info) as source, target.open('wb') as output:
                        while True:
                            chunk = source.read(1024 * 1024)
                            if not chunk:
                                break
                            written += len(chunk)
                            if written > 10 * 1024 * 1024 or total - info.file_size + written > 60 * 1024 * 1024:
                                raise ValueError('The extracted archive expands beyond the allowed size limits.')
                            output.write(chunk)
                    if written != info.file_size:
                        raise ValueError('An archive entry size did not match its ZIP metadata.')
                except Exception:
                    try:
                        target.unlink()
                    except OSError:
                        pass
                    raise
        return count, total

    def _zip_directory_into_workspace(self, source, relative_prefix, workspace):
        source = Path(source).resolve()
        workspace = Path(workspace).resolve()
        archive_dir = workspace / '.kurt_imports'
        archive_dir.mkdir(parents=True, exist_ok=True)
        archive_path = archive_dir / (re.sub(r'[^A-Za-z0-9._-]+', '_', Path(relative_prefix).name or source.name)[:60] + '-' + uuid.uuid4().hex[:8] + '.zip')
        buffer = io.BytesIO()
        file_count = 0
        total = 0
        with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for current, dirs, names in os.walk(source, followlinks=False):
                dirs[:] = [d for d in dirs if not self._skip_context_dir(d) and not (Path(current) / d).is_symlink()]
                for name in sorted(names):
                    path = Path(current) / name
                    if path.is_symlink() or self._skip_context_name(name):
                        continue
                    size = path.stat().st_size
                    if size > 10 * 1024 * 1024:
                        continue
                    total += size
                    if total > MAX_IMPORT_BYTES:
                        raise ValueError('A selected folder exceeds the 20 MB import limit.')
                    local = path.relative_to(source).as_posix()
                    arcname = '/'.join(part for part in (relative_prefix.strip('/'), local) if part)
                    archive.write(path, arcname)
                    file_count += 1
                    if file_count > 3000:
                        raise ValueError('A selected folder contains too many files (maximum 3,000).')
        payload = buffer.getvalue()
        archive_path.write_bytes(payload)
        self._extract_zip_bytes(payload, workspace)
        return file_count, total, archive_path
