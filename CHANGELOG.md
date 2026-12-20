# Changelog

## [0.8.6] - 2026-12-20

### Fixed
- Notebook chats now automatically remove notes whose latest explicit date has passed (when opening a notebook, refreshing notes, or sending a message). Undated notes and multi-date notes whose final date is still upcoming are kept.
- Notebook prompts now state clearly that note IDs are permanent and never shift after deletions, preventing the model from emitting duplicate `DELETE` IDs or hallucinating `- 📓` confirmation lines.
- Notebook chats no longer send the full coding-assistant system prompt or run at `expert` / `high` reasoning effort, fixing multi-minute thinking loops on simple checklist requests.

## [0.8.5] - 2026-12-17

### Removed
- The four starter prompt buttons on the new chat screen: Understand my project, Build a feature, Generate a file and Debug code.

## [0.8.4] - 2026-12-17

### Fixed
- The profile button stays at the bottom of the sidebar, instead of moving with the length of the chat and notebook lists.

## [0.8.3] - 2026-12-17

### Fixed
- Notebook replies are no longer cut off when Kurt mentions the `@@@ NOTE` marker in a sentence; only real NOTE blocks are hidden.
- Notebook chats no longer get the automatic "emit an action block" nudges, so Kurt answers in plain text when there is nothing to save yet.

## [0.8.2] - 2026-12-17

### Fixed
- Kurt starts again: the notebook module was left on the old shared-notebook version, which crashed the browser app at launch with `module 'kurt_notebook' has no attribute 'legacy_notes'`.
- The notebook sidebar list, the New notebook button and the notes button in the browser app now work with per-chat notebooks.

### Removed
- Stale notebook form styles and the unused `misc.txt` build note.

## [0.8.1] - 2026-12-17

### Changed
- Internal modules are named after what they contain, for example `web_handler_chat_turn.py`, instead of numbered parts.
- The New chat and New notebook buttons are smaller, plain until hovered, and show a clearer highlight on hover.

### Fixed
- Notebook chats no longer create files, browse folders or run commands; Kurt only takes notes there and answers a plain role description in a sentence or two.
- Your messages now sit on the right of the chat instead of the left.
- The notebook button at the top right is centred like the other buttons, with the note count as a badge.

## [0.8.0] - 2026-12-17

### Added
- Create a named notebook from the sidebar; it opens its own chat listed under Notebooks, where you message Kurt to jot things down and ask about them any time.
- A notes button in notebook chats to review and delete the saved notes.

### Changed
- Notes now belong to a single notebook and are only used in that notebook's chat, instead of one notebook shared by every chat.
- Notebook notes are stored with their chat, so deleting a notebook deletes its notes, and notebooks are never trimmed by the chat limit.
- Existing notes from `~/.kurt/notebook.json` are moved automatically into a notebook named "Notebook"; the old file is kept as `notebook.json.migrated`.

### Removed
- Dates on notes and the Notebook panel for adding, editing and completing notes by hand.

## [0.7.1] - 2026-12-17

### Changed
- Split the browser application, agent runtime and CLI interaction code into focused internal modules.
- Separate the browser HTML, CSS and JavaScript into packaged assets while retaining the existing local web interface.
- Preserve the existing public CLI, web and agent entry points.

## [0.7.0] - 2026-12-17

### Added
- Notebook: tell Kurt about a quiz, deadline or preference in the browser and it remembers it across chats.
- A Notebook panel in the sidebar to add, edit, complete and delete notes.