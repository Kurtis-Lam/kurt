# Changelog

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