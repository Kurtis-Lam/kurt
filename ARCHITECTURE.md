# Kurt project architecture

## Public entry points

The root-level modules remain the compatibility surface used by the command-line launcher and the rest of the application:

- `kurt.py` owns CLI startup and shared CLI state.
- `kurt_web.py` owns browser-server startup, shared web helpers and the public `KurtWebApp` / `Handler` classes.
- `kurt_agent.py` owns the public agent types, including `AgentSwarm` and `AgentManager`.
- `providers.py`, `kurt_integrations.py`, `kurt_sandbox.py`, `kurt_docs.py` and `kurt_notebook.py` retain their existing responsibilities.

## Internal modules

`kurt_internal/` contains implementation details grouped by area:

- `cli/terminal_ui.py` contains the terminal footer and input UI.
- `cli/chat_turn.py` contains one complete CLI conversation turn.
- `agents/agent_swarm_state_and_messaging.py`, `agents/agent_swarm_generation_and_loops.py` and `agents/agent_swarm_tools_and_workers.py` hold the swarm methods for state and messages, model generation and the agent loops, and tool execution and workers.
- `web/web_app_models_mcp_and_traces.py`, `web/web_app_workspace_and_files.py`, `web/web_app_prompt_commands_and_artifacts.py` and `web/web_app_chats_and_uploads.py` hold the browser app methods for models, MCP and traces; workspaces and files; the system prompt, commands and artifacts; and chats and uploads.
- `web/web_handler_routes.py`, `web/web_handler_settings_and_file_writes.py` and `web/web_handler_chat_turn.py` hold the HTTP handler methods for routing, settings and file writes, and one streamed chat turn.
- `web/assets/` contains the browser interface HTML, CSS and JavaScript. `web_sidebar_chat_and_notes_button.css` is appended after `web.css` and styles the sidebar buttons, your messages and the notebook button.

The public classes are still composed into one `KurtWebApp`, `Handler` and `AgentSwarm` class, so their public names and instance behavior remain stable. The method groups preserve the original method bodies and decorators. The CLI conversation class uses small state accessors for the shared context-percentage value.

## Browser assets and packaging

The web server assembles the separate HTML, CSS and JavaScript assets into the same self-contained HTML response it served previously. `pyproject.toml` includes the internal Python packages and static assets in wheels, so an installed build does not depend on the source checkout being present.
