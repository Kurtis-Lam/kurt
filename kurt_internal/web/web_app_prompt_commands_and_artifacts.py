"""KurtWebApp methods for context import, the system prompt, local reads, terminal commands, file previews and artifacts."""

import kurt_web as _web_core
globals().update({name: value for name, value in vars(_web_core).items() if not name.startswith("__")})

class KurtWebAppPromptCommandsAndArtifacts:
    def import_context(self, chat_id, selected_files=None, selected_folders=None, uploads=None):
        workspace = self.chat_workspace(chat_id)
        source_root = self.workspace()
        imported = 0
        total_bytes = 0
        archives = 0
        recorded = []
        selected_folders = selected_folders if isinstance(selected_folders, list) else []
        selected_files = selected_files if isinstance(selected_files, list) else []
        folders = []
        for value in selected_folders:
            rel = self._safe_context_relative(value, allow_root=True)
            folder = self.resolve_project_access_path(rel, allow_root=True)
            if not folder.is_dir():
                raise ValueError('A selected project folder no longer exists: ' + (rel or source_root.name))
            folders.append((rel, folder))
        folders.sort(key=lambda pair: len(pair[0].split('/')) if pair[0] else 0)
        filtered_folders = []
        for rel, folder in folders:
            if any(not rel or rel == parent or rel.startswith(parent + '/') for parent, _ in filtered_folders):
                continue
            filtered_folders.append((rel, folder))
        for rel, folder in filtered_folders:
            prefix = rel or source_root.name
            count, size, _archive = self._zip_directory_into_workspace(folder, prefix, workspace)
            recorded.append(prefix.strip('/') + '/')
            imported += count
            total_bytes += size
            if total_bytes > MAX_IMPORT_BYTES:
                raise ValueError('The total context import exceeds 20 MB.')
            archives += 1
        for value in selected_files:
            rel = self._safe_context_relative(value)
            if any(not parent or rel == parent or rel.startswith(parent + '/') for parent, _ in filtered_folders):
                continue
            source = self.resolve_project_access_path(rel)
            if not source.is_file() or source.is_symlink() or self._skip_context_name(source.name):
                continue
            size = source.stat().st_size
            if size > 10 * 1024 * 1024:
                raise ValueError('A selected file exceeds the 10 MB per-file import limit: ' + rel)
            total_bytes += size
            if total_bytes > MAX_IMPORT_BYTES:
                raise ValueError('The total context import exceeds 20 MB.')
            target = self.resolve_chat_path(workspace, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            recorded.append(rel)
            imported += 1
        if total_bytes > MAX_IMPORT_BYTES:
            raise ValueError('The total context import exceeds 20 MB.')
        uploads = uploads if isinstance(uploads, list) else []
        upload_groups = {}
        direct_uploads = []
        for item in uploads:
            if not isinstance(item, dict):
                continue
            rel = self._safe_context_relative(item.get('path'))
            if self._skip_context_name(Path(rel).name):
                continue
            try:
                content = base64.b64decode(str(item.get('content') or ''), validate=True)
            except Exception:
                raise ValueError('A local upload is not valid base64 data.')
            if len(content) > 10 * 1024 * 1024:
                raise ValueError('A local upload exceeds the 10 MB per-file limit: ' + rel)
            total_bytes += len(content)
            if total_bytes > MAX_IMPORT_BYTES:
                raise ValueError('The total context import exceeds 20 MB.')
            folder_root = str(item.get('folder_root') or '').strip().replace('\\', '/')
            if folder_root:
                folder_root = self._safe_context_relative(folder_root)
                if rel != folder_root and not rel.startswith(folder_root + '/'):
                    raise ValueError('A folder upload contains a path outside its selected folder.')
                upload_groups.setdefault(folder_root, []).append((rel, content))
            else:
                direct_uploads.append((rel, content))
        for rel, content in direct_uploads:
            target = self.resolve_chat_path(workspace, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            recorded.append(rel)
            imported += 1
        for folder_name, entries in upload_groups.items():
            archive_dir = workspace / '.kurt_imports'
            archive_dir.mkdir(parents=True, exist_ok=True)
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                for rel, content in entries:
                    archive.writestr(rel, content)
            payload = buffer.getvalue()
            archive_name = re.sub(r'[^A-Za-z0-9._-]+', '_', folder_name)[:48] or 'folder'
            (archive_dir / (archive_name + '-' + uuid.uuid4().hex[:8] + '.zip')).write_bytes(payload)
            count, _size = self._extract_zip_bytes(payload, workspace)
            recorded.extend(entry_rel for entry_rel, _content in entries)
            imported += count
            archives += 1
        self._record_uploads(workspace, recorded)
        items = self.context_file_list(chat_id)
        message = f'Added {imported} file(s) to this chat.'
        if archives:
            message += f' Unpacked {archives} selected folder(s).'
        return {'ok': True, 'files': imported, 'items': items, 'bytes': total_bytes, 'archives': archives,
                'workspace': str(workspace), 'message': message}

    def context_contents(self, chat_id):
        root = self.chat_workspace(chat_id, create=False)
        chunks = []
        used = 0
        skipped = 0
        truncated = 0
        paths = []
        for current, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if not self._skip_context_dir(d) and d not in ('.kurt_imports', '.kurt_inputs'))
            for name in files:
                path = Path(current) / name
                if self._skip_context_name(name) or path.is_symlink() or '.kurt_imports' in path.parts:
                    continue
                paths.append(path)
        paths.sort(key=lambda path: (
            0 if path.name.startswith('pasted-text-') and path.suffix.lower() == '.txt' else 1,
            path.relative_to(root).as_posix().lower(),
        ))
        for path in paths:
            extracted_note = ''
            try:
                raw = path.read_bytes()
                if b'\x00' in raw[:4096] or path.suffix.lower() in KD.EXTRACTABLE:
                    content = KD.extract_text(path, raw)
                    if not content:
                        skipped += 1
                        continue
                    extracted_note = ' (text extracted from ' + path.suffix.lower().lstrip('.') + '; edit the original with a script)'
                else:
                    content = KD.decode_text(raw)
            except (OSError, UnicodeError):
                skipped += 1
                continue
            rel = path.relative_to(root).as_posix()
            header = f'\n--- FILE: {rel}{extracted_note} ---\n'
            remaining = MAX_WORKSPACE_CONTEXT - used - len(header) - 1
            if remaining <= 0:
                skipped += 1
                continue
            if len(content) > remaining:
                suffix = '\n[Content truncated in this prompt to fit the 1.4 MB inline context budget. The full file remains in the chat workspace.]'
                content = content[:max(0, remaining - len(suffix))] + suffix
                truncated += 1
            block = header + content + '\n'
            chunks.append(block)
            used += len(block)
        intro = 'Text file contents from this conversation’s isolated temporary workspace. Uploaded ZIP files are kept as ZIP files and are not unpacked; selected folders are unpacked into the workspace.'
        if truncated:
            intro += f'\n{truncated} text file(s) are partially included because the inline text context is limited to 1.4 MB; the full files remain in the workspace.'
        if skipped:
            intro += f'\n{skipped} file(s) were omitted from inline text context because they were binary or unreadable; the original attachments remain in this workspace.'
        zip_paths = [item['path'] for item in self.context_file_list(chat_id) if item.get('archive')]
        if zip_paths:
            intro += '\nZIP files attached and not unpacked: ' + ', '.join(zip_paths[:40]) + '. Extract one only if the user asks you to work with its contents.'
        image_paths = [item['path'] for item in self.context_file_list(chat_id) if item.get('image')]
        if image_paths:
            intro += '\nImage attachments available in the workspace: ' + ', '.join(image_paths[:80])
            if len(image_paths) > 80:
                intro += f' (and {len(image_paths) - 80} more)'
            intro += '\nOnly make visual claims when the active model/provider has actual vision input or an available image-reading tool.'
        return intro + ('\n' + ''.join(chunks) if chunks else '\n(No readable text files attached yet.)')

    def chat_system_prompt(self, chat_id, effort=UNIFIED_EFFORT):
        chat = self.get_chat(chat_id) or {}
        if notebook.is_notebook(chat):
            user_name = " ".join(str(self.settings.get("user_name") or "").split())[:60]
            prompt = "You are Kurt, a fast and reliable personal notebook assistant."
            if user_name:
                prompt += "\nThe user's name is " + user_name + ". Call them by this name when it feels natural; do not overuse it."
            prompt += self.time_context_text()
            prompt += notebook.prompt_text(chat)
            prompt += "\n" + NOTEBOOK_NO_TOOLS_INSTRUCTIONS
            return prompt
        root = self.chat_work_root(chat_id, create=False)
        custom = str(self.settings.get("system_prompt") or "").strip()
        base = custom or K.SYSTEM.replace("{cwd}", str(root))
        if "{cwd}" in base: base = base.replace("{cwd}", str(root))
        if "KURT WEB INTERFACE RULES:" not in base:
            base += "\n" + WEB_INSTRUCTIONS
        if "KURT ACTION BLOCK SYNTAX:" not in base:
            base += "\n" + ACTION_SYNTAX_INSTRUCTIONS
        mode_rules = UNIFIED_INSTRUCTIONS
        always_allow = bool(self.settings.get("always_allow"))
        effort_rules = EFFORT_INSTRUCTIONS.get(effort, EFFORT_INSTRUCTIONS["thinking"])
        linked = str(chat.get("linked_folder") or "").strip()
        prompt = (base + "\n" + KURT_IDENTITY_INSTRUCTIONS + "\n" + WORKING_PRINCIPLES_INSTRUCTIONS + "\n" + FILE_ACTION_INSTRUCTIONS + "\n" + COMPLETION_SUMMARY_INSTRUCTIONS + "\n" + CLI_WORKFLOW_INSTRUCTIONS + "\n" + mode_rules + "\n" + effort_rules + "\n" + RESPONSE_FORMAT_INSTRUCTIONS)
        prompt += "\nCurrent session working root: " + str(root)
        prompt += "\nWorking root type: " + ("USER-LINKED FOLDER" if linked else "PRIVATE PER-CHAT ISOLATED WORKSPACE") + " (relative paths resolve here; absolute paths reach anywhere on this computer). " + ("Always allow is ON: file changes, deletions, and commands are approved automatically." if always_allow else "Every file change, deletion, and state-changing command needs the user's approval.")
        prompt += "\nUser home for absolute/relative local read paths: " + str(Path.home())
        user_name = " ".join(str(self.settings.get("user_name") or "").split())[:60]
        if user_name:
            prompt += "\nThe user's name is " + user_name + ". Call them by this name when it feels natural; do not overuse it."
        prompt += "\nSession workspace tree:\n" + self.tree(root)
        prompt += "\nUse READ/LIST or read-only shell commands (grep, ls, cat, find, git status/log/diff) for inspection anywhere on this computer. " + ("File changes, deletions, and commands run without a pause because Always allow is on." if always_allow else "File changes, deletions, and state-changing commands pause for user approval.")
        image_tools = self.image_generation_mcp_tools()
        if image_tools:
            prompt += "\n\nCONNECTED IMAGE-GENERATION MCP TOOLS (available in the slash picker):\n"
            prompt += "\n".join("- /{} — {} / {}: {}".format(
                item.get("command"), item.get("server_name"), item.get("tool_name"),
                str(item.get("description") or "").replace("\n", " ")[:300],
            ) for item in image_tools[:30])
            prompt += ("\nWhen the user requests image generation, identify the best matching slash command "
                         "and explain that they must type / and select it; do not claim execution until "
                         "the MCP tool has actually been invoked.")
        else:
            prompt += ("\n\nIMAGE GENERATION MCP STATUS: no connected image-generation tool was found. "
                       "When asked to generate an image, say that an image-generation MCP must be "
                       "connected in Settings > MCP servers (for example local ComfyUI MCP) before "
                       "Kurt can generate it. Do not claim that you generated an image.")
        prompt += self.time_context_text()
        prompt += self.usage_context_text(chat_id)
        prompt += notebook.prompt_text(chat)
        if notebook.is_notebook(chat):
            prompt += "\n" + NOTEBOOK_NO_TOOLS_INSTRUCTIONS
        try:
            snapshot_dir = self.chat_workspace(chat_id) / ".kurt"
            snapshot_dir.mkdir(parents=True, exist_ok=True)
            snapshot_path = snapshot_dir / "system_prompt.txt"
            snapshot = prompt
            for key_entry in K.PROVIDER_KEYS:
                secret = str(key_entry.get("value") or "")
                if len(secret) >= 8:
                    snapshot = snapshot.replace(secret, "[REDACTED API KEY]")
            snapshot_path.write_text(snapshot, encoding="utf-8")
            prompt += "\nActive system prompt snapshot (search it with grep): " + str(snapshot_path)
        except Exception:
            pass
        return prompt

    def resolve_agent_path(self, value, allow_missing=True):
        raw = str(value or "").strip()
        if not raw:
            raise ValueError("Agent paths cannot be empty.")
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = Path.home() / candidate
        try:
            resolved = candidate.resolve(strict=not allow_missing)
        except OSError as exc:
            raise ValueError("Could not resolve that local path: " + str(exc)) from exc
        return resolved

    def read_agent_file(self, value):
        path = self.resolve_agent_path(value, allow_missing=False)
        if not path.is_file():
            raise ValueError("Agent READ target is not a regular file.")
        size = path.stat().st_size
        if size > 20_000_000:
            raise ValueError("That file exceeds the 20 MB per-read limit. Read a smaller file or a relevant section.")
        raw = path.read_bytes()
        if b"\x00" in raw[:4096]:
            raise ValueError("That file appears to be binary. Attach it explicitly or use a supported image input.")
        try:
            return raw.decode("utf-8")
        except UnicodeError as exc:
            raise ValueError("That file is not valid UTF-8 text.") from exc

    def list_agent_directory(self, value=""):
        path = self.resolve_agent_path(value or str(Path.home()), allow_missing=False)
        if not path.is_dir():
            raise ValueError("Agent LIST target is not a directory.")
        items = []
        for item in sorted(path.iterdir(), key=lambda entry: (not entry.is_dir(), entry.name.casefold())):
            try:
                is_link = item.is_symlink()
                if is_link:
                    items.append({"name": item.name, "path": str(item), "directory": False, "size": 0, "symlink": True})
                    continue
                is_dir = item.is_dir()
                is_file = item.is_file()
                if not (is_dir or is_file):
                    continue
                size = item.stat().st_size if is_file else 0
                items.append({"name": item.name, "path": str(item), "directory": is_dir, "size": size, "symlink": False})
            except OSError:
                continue
            if len(items) >= 500:
                items.append({"name": "… listing truncated at 500 entries …", "path": "", "directory": False, "size": 0})
                break
        return path, items

    def is_readonly_command(self, chat_id, command):
        return readonly_command_ok(command)

    def run_agent_command(self, chat_id, command, timeout=120):
        """Compatibility wrapper; all commands now use the session sandbox."""
        return self.run_command(chat_id, command, timeout=timeout)

    def agent_artifacts_from_answer(self, answer):
        artifacts = []
        errors = []
        for match in AGENT_WRITE_ACTION_RE.finditer(str(answer or "")):
            target_text = match.group(1).strip()
            content = match.group(2)
            try:
                original_target = Path(target_text).expanduser()
                if not original_target.is_absolute():
                    raise ValueError("AGENT_WRITE requires an absolute target path.")
                if original_target.is_symlink():
                    raise ValueError("Symbolic-link targets cannot be modified.")
                target = self.resolve_agent_path(target_text, allow_missing=True)
                if target.exists() and target.is_dir():
                    raise ValueError("The target is a directory, not a file.")
                if len(content.encode("utf-8")) > 2_000_000:
                    raise ValueError("The proposed file exceeds the 2 MB review-card limit.")
                if target.is_file() and target.stat().st_size > 20_000_000:
                    raise ValueError("The existing target is larger than the 20 MB review limit.")
                if target.is_file():
                    digest = hashlib.sha256()
                    with target.open("rb") as handle:
                        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                            digest.update(chunk)
                    expected_hash = digest.hexdigest()
                else:
                    expected_hash = None
                validation = validate_content(target.name, content)
                if not validation.get("ok", False):
                    raise ValueError(validation.get("message") or "The proposed file did not pass validation.")
                artifacts.append({
                    "kind": "agent_file", "path": str(target), "target_path": str(target),
                    "content": content, "exists": target.exists(),
                    "expected_sha256": expected_hash, "approval_required": True,
                    "validation": {"ok": True, "checked": bool(validation.get("checked")),
                                   "message": "Ready for your approval · not written"},
                })
            except Exception as exc:
                errors.append("{}: {}".format(target_text or "AGENT_WRITE", exc))
        return artifacts, errors

    def chat_environment(self, chat_id):
        chat_id = str(chat_id or "")
        if not re.fullmatch(r"[0-9a-fA-F]{32}", chat_id):
            raise ValueError("Invalid conversation environment ID.")
        base = (CONFIG_DIR / "web_envs").resolve()
        root = (base / chat_id).resolve()
        root.relative_to(base)
        root.mkdir(parents=True, exist_ok=True)
        try:
            root.chmod(0o700)
        except OSError:
            pass
        return root

    @staticmethod
    def _command_needs_pip(command):
        return bool(re.search(r"(?i)\bpip3?\b|-m\s+pip\b|\bensurepip\b", str(command or "")))

    def _build_environment(self, env_root, with_pip):
        bin_dir = env_root / ("Scripts" if os.name == "nt" else "bin")
        python = bin_dir / ("python.exe" if os.name == "nt" else "python")
        if not python.is_file():
            venv.EnvBuilder(with_pip=False, clear=False, symlinks=(os.name != "nt")).create(env_root)
        if not python.is_file():
            raise RuntimeError("The private environment for this conversation could not be created.")
        if with_pip:
            pip = bin_dir / ("pip.exe" if os.name == "nt" else "pip")
            if not pip.exists():
                result = subprocess.run([str(python), "-m", "ensurepip", "--default-pip"],
                                        capture_output=True, text=True, timeout=180, check=False)
                if result.returncode != 0:
                    raise RuntimeError("Could not install pip into the private environment: " + (result.stderr or result.stdout or "").strip()[-400:])
        return env_root

    def prewarm_chat_environment(self, chat_id, with_pip=False):
        """Start building this chat's venv in the background; reuse any build already running."""
        env_root = self.chat_environment(chat_id)
        key = (str(env_root), bool(with_pip))
        with self._env_jobs_lock:
            job = self._env_jobs.get(key)
            if job is None or (job.done() and job.exception() is not None):
                job = self._env_pool.submit(self._build_environment, env_root, bool(with_pip))
                self._env_jobs[key] = job
        return job

    def ensure_chat_environment(self, chat_id, with_pip=False):
        """Only built when a command actually needs it; waits for a background prewarm if one is running."""
        return self.prewarm_chat_environment(chat_id, with_pip=with_pip).result()

    def run_command(self, chat_id, command, timeout=120, tty=None, on_output=None):
        started = time.monotonic()
        active_root = None
        self.trace(chat_id, "command.start", command=command, timeout=timeout, tty=tty)
        try:
            private_workspace = self.chat_workspace(chat_id)
            env_root = self.ensure_chat_environment(chat_id, with_pip=self._command_needs_pip(command))
            active_root = self.chat_work_root(chat_id)
            outcome = run_workspace_command(
                private_workspace, env_root, command, timeout=timeout, tty=tty, on_output=on_output,
                working_directory=active_root,
                writable_roots=[private_workspace, active_root, env_root,
                                private_workspace / ".tmp", private_workspace / ".home", Path.home()],
            )
        except Exception as exc:
            self.trace(chat_id, "command.error", command=command, working_directory=str(active_root or ""),
                       seconds=round(time.monotonic() - started, 3), error=exc)
            raise
        details = {key: value for key, value in outcome.items() if key != "output"} if isinstance(outcome, dict) else {}
        self.trace(chat_id, "command.result", command=command, working_directory=str(active_root),
                   seconds=round(time.monotonic() - started, 3), ok=details.get("ok"), returncode=details.get("returncode"),
                   details=details, output=outcome.get("output") if isinstance(outcome, dict) else str(outcome))
        return outcome

    def preview_cap_for(self, root):
        root = Path(root).resolve()
        now = time.time()
        with self.preview_lock:
            for cap in [key for key, entry in self.preview_caps.items() if entry["expires"] < now]:
                self.preview_caps.pop(cap, None)
            for cap, entry in self.preview_caps.items():
                if entry["root"] == root:
                    entry["expires"] = now + PREVIEW_CAP_TTL
                    return cap
            cap = secrets.token_urlsafe(24)
            self.preview_caps[cap] = {"root": root, "expires": now + PREVIEW_CAP_TTL}
            return cap

    def preview_root(self, chat_id, area):
        if not self.get_chat(chat_id):
            raise ValueError("Conversation not found.")
        if str(area or "work") == "private":
            return self.chat_workspace(chat_id)
        return self.chat_work_root(chat_id)

    @staticmethod
    def _preview_rel(root, value):
        raw = str(value or "").replace("\\", "/").strip()
        if not raw:
            raise ValueError("A file path is required.")
        root = Path(root).resolve()
        if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
            try:
                raw = Path(os.path.abspath(raw)).relative_to(root).as_posix()
            except ValueError:
                raise ValueError("That file is outside this conversation's workspace.")
        parts = [part for part in raw.split("/") if part not in ("", ".")]
        if not parts or any(part == ".." for part in parts):
            raise ValueError("The file path is not valid.")
        if any(part.startswith(".") for part in parts) or any(part.lower() in PREVIEW_BLOCKED_DIRS for part in parts[:-1]) or KurtWebApp._skip_context_name(parts[-1]):
            raise ValueError("That path is not available for preview.")
        return "/".join(parts)

    @staticmethod
    def _preview_target(root, rel):
        root = Path(root).resolve()
        current = root
        for part in rel.split("/"):
            current = current / part
            if current.is_symlink():
                raise ValueError("Symbolic links cannot be previewed.")
        try:
            target = current.resolve(strict=True)
        except OSError:
            raise ValueError("File not found: " + rel)
        target.relative_to(root)
        if not target.is_file():
            raise ValueError("That path is not a regular file: " + rel)
        return target

    def open_preview_file(self, chat_id, area, value, include_text=True):
        root = self.preview_root(chat_id, area)
        rel = self._preview_rel(root, value)
        target = self._preview_target(root, rel)
        size = target.stat().st_size
        result = {
            "name": target.name, "path": rel, "area": "private" if str(area) == "private" else "work",
            "size": size, "mime": preview_mime(target.name).split(";")[0],
            "url": "/preview/{}/{}".format(self.preview_cap_for(root), quote(rel)),
        }
        if include_text and size <= PREVIEW_TEXT_LIMIT and preview_is_text(target):
            result["content"] = target.read_text(encoding="utf-8", errors="replace")
        return result

    def stage_preview(self, chat_id, name, content):
        if not re.fullmatch(r"[0-9a-fA-F]{32}", str(chat_id or "")) or not self.get_chat(chat_id):
            raise ValueError("Conversation not found.")
        data = str(content if content is not None else "").encode("utf-8")
        if len(data) > PREVIEW_STAGE_LIMIT:
            raise ValueError("Previews are limited to 5 MB.")
        safe = re.sub(r"[^\w.\- ]+", "_", os.path.basename(str(name or "").replace("\\", "/"))).strip(" .")[:80] or "preview.html"
        digest = hashlib.sha256(safe.encode("utf-8") + b"\0" + data).hexdigest()[:20]
        base = (CONFIG_DIR / "web_previews" / str(chat_id)).resolve()
        folder = base / digest
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / safe
        if not target.is_file():
            target.write_bytes(data)
        try:
            os.utime(folder, None)
            cutoff = time.time() - 2 * 86400
            for child in base.iterdir():
                if child != folder and child.is_dir() and child.stat().st_mtime < cutoff:
                    shutil.rmtree(child, ignore_errors=True)
        except OSError:
            pass
        return {"name": safe, "url": "/preview/{}/{}".format(self.preview_cap_for(folder), quote(safe))}

    @staticmethod
    def _snapshot_outputs(root, limit=4000, max_depth=6):
        found = {}
        root = Path(root)
        base_depth = len(root.parts)
        try:
            for current, dirs, files in os.walk(root, followlinks=False):
                depth = len(Path(current).parts) - base_depth
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in PREVIEW_BLOCKED_DIRS and not (Path(current) / d).is_symlink())
                if depth >= max_depth:
                    dirs[:] = []
                for name in files:
                    if name.startswith(".") or name.endswith((".pyc", ".pyo")) or KurtWebApp._skip_context_name(name):
                        continue
                    full = Path(current) / name
                    try:
                        if full.is_symlink():
                            continue
                        stat = full.stat()
                    except OSError:
                        continue
                    found[full.relative_to(root).as_posix()] = (stat.st_size, stat.st_mtime_ns)
                    if len(found) >= limit:
                        return found
        except OSError:
            pass
        return found

    def display_chat_path(self, chat_id, value):
        try:
            path = Path(value).expanduser().resolve(strict=False)
            root = self.chat_work_root(chat_id, create=False).resolve(strict=False)
            try:
                rel = path.relative_to(root).as_posix()
                return "./" if rel in ("", ".") else "./" + rel
            except ValueError:
                pass
            try:
                return "~/" + path.relative_to(Path.home().resolve()).as_posix()
            except ValueError:
                return str(path)
        except Exception:
            return str(value or "")

    def collect_user_outputs(self, chat_id, before=None, limit=12):
        root = self.chat_work_root(chat_id)
        previous = before or {}
        after = self._snapshot_outputs(root)
        results = []
        for rel in sorted(key for key, signature in after.items()
                          if previous.get(key) != signature and Path(key).suffix.lower() in self.USER_OUTPUT_EXTENSIONS):
            try:
                info = self.open_preview_file(chat_id, "work", rel, include_text=False)
            except (ValueError, OSError):
                continue
            if not info.get("size"):
                continue
            results.append({"kind": "file_ref", **info, "workspace_written": True, "approval_required": False,
                            "validation": {"ok": True, "checked": True, "message": "Generated result · verified on disk"}})
            if len(results) >= limit:
                break
        return results

    def run_python_artifact(self, chat_id, name, path=None, content=None, area="work", timeout=120):
        if not self.get_chat(chat_id):
            raise ValueError("Conversation not found.")
        private = self.chat_workspace(chat_id)
        work_root = self.chat_work_root(chat_id).resolve()
        script = None
        display = ""
        if path:
            try:
                root = self.preview_root(chat_id, area)
                rel = self._preview_rel(root, path)
                target = self._preview_target(root, rel)
                if target.suffix.lower() not in (".py", ".pyw"):
                    raise ValueError("Only Python files can be run from the file card.")
                script = target
                display = rel
            except ValueError:
                if content is None:
                    raise
        if script is None:
            text = str(content or "")
            if not text.strip():
                raise ValueError("There is no Python code to run.")
            if len(text.encode("utf-8")) > PREVIEW_STAGE_LIMIT:
                raise ValueError("Python files run from the card are limited to 5 MB.")
            safe = re.sub(r"[^\w.\-]+", "_", os.path.basename(str(name or "script.py").replace("\\", "/"))).strip(".") or "script.py"
            if not safe.lower().endswith((".py", ".pyw")):
                safe += ".py"
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]
            temp_dir = private / ".tmp"
            temp_dir.mkdir(parents=True, exist_ok=True)
            script = temp_dir / "kurt_card_{}_{}".format(digest, safe)
            script.write_text(text, encoding="utf-8")
            display = safe
        try:
            shown = script.relative_to(work_root).as_posix()
        except ValueError:
            shown = str(script)
        quoted = subprocess.list2cmdline([shown]) if os.name == "nt" else shlex.quote(shown)
        before = self._snapshot_outputs(work_root)
        try:
            try:
                source_text = script.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                source_text = ""
            needs_terminal = bool(re.search(r"^\s*(?:import\s+curses|from\s+curses\b)|\bcurses\.wrapper\b|\bcurses\.initscr\b", source_text, re.M))
            if needs_terminal:
                result = self.run_command(chat_id, "python " + quoted, timeout=timeout, tty={"keys": [], "timeout": 15})
                if isinstance(result, dict) and result.get("output"):
                    result["output"] = "This program needs a terminal, so it ran in a pseudo terminal for up to 15 seconds with no keys pressed.\n" + result["output"]
            else:
                result = self.run_command(chat_id, "python " + quoted, timeout=timeout)
        except Exception as exc:
            result = {"ok": False, "returncode": -1, "output": str(exc), "elapsed": None}
        after = self._snapshot_outputs(work_root)
        files = []
        for rel in sorted(key for key, sig in after.items() if before.get(key) != sig)[:24]:
            try:
                info = self.open_preview_file(chat_id, "work", rel, include_text=False)
            except (ValueError, OSError):
                continue
            files.append({key: info[key] for key in ("name", "path", "area", "size", "mime", "url")})
        output = str(result.get("output") or "")
        if len(output) > 200000:
            output = output[:200000] + "\n... output truncated ..."
        return {"ok": bool(result.get("ok")), "returncode": result.get("returncode", -1),
                "output": output or "(No output.)", "elapsed": result.get("elapsed"),
                "command": "python " + display, "files": files}

    def search_web(self, query):
        return _web_search(query)

    @staticmethod
    def tree(root, limit=220):
        rows = []
        for current, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if not KurtWebApp._skip_context_dir(d))
            for name in sorted(files):
                if KurtWebApp._skip_context_name(name) or name == '.DS_Store':
                    continue
                rows.append(str((Path(current) / name).relative_to(root)).replace('\\', '/'))
                if len(rows) >= limit:
                    rows.append('... (truncated)')
                    return '\n'.join(rows)
        return '\n'.join(rows) or '(empty workspace)'

    def artifacts_from_answer(self, answer, chat_id):
        artifacts = []
        errors = []
        proposals = []
        for kind, arg, body in K.BLOCK_RE.findall(str(answer or "")):
            if kind in ("WRITE", "EDIT"):
                proposals.append((kind, arg.strip(), body))
        for match in AGENT_WRITE_ACTION_RE.finditer(str(answer or "")):
            proposals.append(("AGENT_WRITE", match.group(1).strip(), match.group(2)))
        for kind, filename, body in proposals:
            try:
                if len(body.encode("utf-8")) > 2_000_000:
                    raise ValueError("The proposed file exceeds the 2 MB review limit.")
                path = self.resolve_working_path(chat_id, filename, allow_missing=True)
                if path.exists() and (path.is_symlink() or not path.is_file()):
                    raise ValueError("The target is not a regular file.")
                existed = path.is_file()
                content = body
                if kind == "EDIT":
                    if not existed:
                        raise ValueError("EDIT target does not exist. Read the correct file first.")
                    old = path.read_text(encoding="utf-8")
                    pairs = K.PAIR_RE.findall(body)
                    if not pairs:
                        raise ValueError("EDIT block contains no valid SEARCH/REPLACE pair.")
                    content = old
                    for search, replacement in pairs:
                        start, finish, how, fix = K.find_span(content, search)
                        if start is None: raise ValueError("The exact SEARCH text could not be found.")
                        if how not in ("exact", "trimmed"): replacement = K.reindent(replacement, fix)
                        content = content[:start] + replacement + content[finish:]
                if not content.endswith("\n"): content += "\n"
                validation = validate_content(path.name, content)
                if not validation.get("ok", False):
                    raise ValueError(validation.get("message") or "Syntax validation failed.")
                linked = str((self.get_chat(chat_id) or {}).get("linked_folder") or "").strip()
                working_root = str(self.chat_work_root(chat_id).resolve())
                expected_hash = hashlib.sha256(path.read_bytes()).hexdigest() if existed else None
                outside_working_root = False
                try:
                    relative_display = str(path.relative_to(Path(working_root).resolve())).replace("\\", "/")
                except ValueError:
                    outside_working_root = True
                    relative_display = str(path)
                artifact = {
                    "kind": "local_file" if outside_working_root else ("linked_file" if linked else "workspace_file"),
                    "path": relative_display,
                    "target_path": str(path),
                    "linked_root": linked,
                    "content": content,
                    "exists": existed,
                    "expected_sha256": expected_hash,
                    "approval_required": True,
                    "workspace_written": False,
                    "validation": {"ok": True, "checked": bool(validation.get("checked")),
                                   "message": "Ready for approval · not saved"},
                    "source": kind,
                }
                artifacts.append(artifact)
            except Exception as exc:
                errors.append("{}: {}".format(filename or "(unnamed file)", exc))
        for match in SYSTEM_PROMPT_ACTION_RE.finditer(str(answer or "")):
            proposed = match.group(1).strip()
            if not proposed: errors.append("Kurt system prompt: proposed prompt is empty."); continue
            if len(proposed) > 40000: errors.append("Kurt system prompt: replacement exceeds 40,000 characters."); continue
            artifacts.append({"kind":"system_prompt","path":"Kurt system prompt","content":proposed,
                              "validation":{"ok":True,"checked":True,"message":"Ready to review · not saved yet"}})
        return artifacts, errors

    def store_chat_input(self, chat_id, content, turn_number):
        root = self.chat_workspace(chat_id, create=False)
        if not root.is_dir():
            return
        folder = root / '.kurt_inputs'
        folder.mkdir(parents=True, exist_ok=True)
        try:
            folder.chmod(0o700)
        except OSError:
            pass
        filename = 'request-{:04d}.txt'.format(max(1, int(turn_number)))
        path = folder / filename
        path.write_text(str(content or ''), encoding='utf-8')
        try:
            path.chmod(0o600)
        except OSError:
            pass

    def context_file_count(self, chat_id):
        return len(self.context_file_list(chat_id))