# Kurt

**Your local coding companion.**

Kurt is an AI-powered coding companion that brings local and hosted AI models into a unified coding environment. Work through a browser-based interface or directly in your terminal, manage projects, execute tasks, edit files, and delegate complex work — all through one assistant.

Kurt supports local models through Ollama and hosted models through providers such as Anthropic, OpenAI, Grok, Gemini, OpenRouter, and OpenAI-compatible APIs.

## Features

- **Dual interfaces** — Switch between a browser-based workspace and a terminal interface.
- **Multiple model providers** — Use local models or connect hosted AI providers.
- **Normal and Agent modes** — Handle everyday coding tasks or multi-step workflows.
- **Approval-based execution** — Review commands and file changes before they are executed or saved.
- **Isolated workspaces** — Each conversation has its own workspace and Python environment.
- **Sandboxed execution** — Commands are restricted through Kurt's execution environment.
- **Multi-agent workflows** — Agent mode can delegate certain tasks to read-only subagents.
- **Project-aware coding** — Link a project directory and let Kurt work with its files.
- **Notebooks** — Create a named notebook in the browser and chat with Kurt to jot things down, then ask about them any time.
- **Skills** — Extend Kurt with reusable instructions and workflows.
- **MCP integrations** — Connect external tools through Model Context Protocol servers.
- **Conversation continuity** — Continue conversations across the browser and terminal.
- **Model configuration** — Manage models, provider keys, routing, context and hardware settings.

## Interfaces

| Command | Description |
|---|---|
| `kurt` | Launch the browser interface |
| `kurt --cli` | Launch the terminal interface |
| `kurt --port 8080` | Launch the browser interface on a custom port |
| `kurt --localhost` | Alias for the browser interface |

The browser interface and terminal interface share the same conversations, configuration and core data.

## Installation

### macOS

1. Download or clone this repository.
2. Open Terminal and navigate to the project folder.
3. Run:

```bash
bash install.sh
```

### Windows

1. Download or clone this repository.
2. Open the project folder.
3. Run:

```bat
install.bat
```

### Local models

Kurt uses Ollama for local inference.

Install Ollama before using local models. Kurt can start Ollama and guide you through downloading its default model during initial setup.

### Hosted models

Configure your API keys through Kurt's settings or the terminal interface. Supported providers include Claude, OpenAI, Grok, Gemini, OpenRouter and compatible endpoints.

## Browser interface

Start Kurt:

```bash
kurt
```

The browser interface opens at:

```text
http://127.0.0.1:1277
```

To use a different port:

```bash
kurt --port 8080
```

To stop Kurt, press `Ctrl+C` in the terminal.

## Terminal interface

Navigate to your project directory and launch Kurt:

```bash
cd my-project
kurt --cli
```

You can also resume previous conversations:

```bash
kurt --cli --resume
kurt --cli --resume 3
```

Start directly in Agent mode:

```bash
kurt --cli --mode agent
```

## Modes

### Normal

Designed for everyday assistance, straightforward coding tasks, questions, file work and general development workflows.

### Agent

Designed for more complex, multi-step tasks. Agent mode can use higher reasoning effort and delegate certain analytical tasks to read-only subagents.

Both modes can work with files and commands within the permitted workspace boundaries. File changes and command execution require approval.

## Workspace linking

When starting a conversation, Kurt can offer to link the current directory.

A linked folder allows Kurt to work with your project files. If you choose not to link a folder, Kurt can instead work within its private conversation workspace.

Link or unlink a project through the terminal:

```text
/link [path]
/unlink
```

## Approval system

Kurt does not silently execute approved-workflow commands or save proposed changes without confirmation.

When Kurt proposes a command or file change, you can review the command or diff before deciding whether to approve it.

- Commands require approval.
- File changes require approval.
- Declined actions are reported back to the assistant.
- Approval defaults to no.

## Commands

| Command | Description |
|---|---|
| `/new` | Start a new conversation |
| `/chats` | View conversations |
| `/resume [n\|id]` | Resume a conversation |
| `/rename` | Rename a conversation |
| `/delete` | Delete a conversation |
| `/mode [normal\|agent]` | Switch modes |
| `/link [path]` | Link a project folder |
| `/unlink` | Unlink the project folder |
| `/workspace` | View workspace details |
| `/env [pip\|reset]` | Manage the conversation environment |
| `/files` | View workspace files |
| `/add <path>` | Add files to the workspace |
| `@path` | Attach a file to a message |
| `/undo` | Restore the last saved file change in the session |
| `/models` | Manage model selection |
| `/route` | Manage model routing |
| `/keys` | Manage provider keys |
| `/system-prompt` | View or manage the system prompt |
| `/speed` | Configure local model speed |
| `/think` | Configure reasoning settings |
| `/fast` | Configure fast-mode settings |
| `/context` | Configure context settings |
| `/help` | Display help |
| `/exit` | Exit Kurt |

## Notebooks

Choose **New notebook** in the browser sidebar and give it a name. Kurt creates a chat for it under **Notebooks**. Message that chat to jot things down ("remind me that the flight leaves Saturday at 9"), and ask about them whenever you like ("when does my flight leave?"). You can ask Kurt to change or forget a note, or open the notes list from the book button at the top of the chat to review or delete notes.

Each notebook belongs to its own chat, and its notes are only used in that chat. They are stored with the chat in `~/.kurt/chats.json`, and deleting the notebook deletes its notes. All notes in a notebook are included in the prompt sent to the selected model, including hosted providers. Notebooks use normal chat rather than Agent mode, and the terminal interface does not update them.

Notes saved by earlier versions in `~/.kurt/notebook.json` are moved into a notebook named "Notebook" on first start, and the old file is kept as `notebook.json.migrated`.

## Skills

Skills extend Kurt with reusable instructions and workflows.

In the browser interface, create, edit and remove custom skills through Settings → Skills. Skills can be selected from the `/` menu when needed.

## MCP integrations

Kurt supports Model Context Protocol integrations.

- **Local stdio servers** — Launch trusted local MCP executables.
- **Remote Streamable HTTP servers** — Connect to remote MCP endpoints with custom headers.

Connected tools can be selected through the chat interface.

MCP servers may execute code or access external resources depending on their implementation and permissions. Only connect servers you trust.

## Project instructions

Place a `KURT.md` file in the root of your project to provide standing project-specific instructions.

The terminal interface automatically includes these instructions when working in the project.

## How Kurt works

Kurt's browser and terminal interfaces share core data stored locally.

| Data | Location |
|---|---|
| Configuration and model settings | `~/.kurt/` |
| Conversations | `~/.kurt/chats.json` |
| Browser settings | `~/.kurt/web_settings.json` |
| Notebooks | Stored with their chats in `~/.kurt/chats.json` |
| Custom browser skills | `~/.kurt/web_skills/` |
| Private conversation workspaces | `~/.kurt/web_workspaces/` |
| Conversation Python environments | `~/.kurt/web_envs/` |

Each conversation has its own workspace and Python environment. This helps keep dependencies and temporary files separated between conversations.

On macOS, Kurt uses a sandbox for command execution. On platforms without the supported command sandbox, unrestricted command execution is refused rather than falling back to unrestricted execution.

## Configuration

Kurt supports environment variables for configuration.

| Variable | Description |
|---|---|
| `KURT_MODEL` | Override the configured model |
| `KURT_WEB_PORT` | Browser interface port |
| `KURT_WEB_FALLBACK_PORT` | Fallback browser interface port |
| `KURT_CTX` | Override context size |
| `KURT_THREADS` | Override CPU thread configuration |
| `KURT_BATCH` | Override batch size |
| `KURT_THINK` | Force thinking on or off for local models |
| `KURT_TUNE` | Control hardware auto-tuning |
| `OLLAMA_HOST` | Configure the Ollama server address |
| `HF_TOKEN` | Hugging Face token for gated models |

## Uninstallation

### macOS

Run:

```bash
bash uninstall.sh
```

### Windows

Run:

```bat
uninstall.bat
```

## License

Kurt is released under the MIT License. See [LICENSE](LICENSE) for details.