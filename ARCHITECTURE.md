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
- `agents/agent_swarm_parts_*.py` divide the swarm implementation into ordered method groups.
- `web/web_app_parts_*.py` and `web/web_handler_parts_*.py` divide the browser app and HTTP handler into ordered method groups.
- `web/assets/` contains the browser interface HTML, CSS and JavaScript.

The public classes are still composed into one `KurtWebApp`, `Handler` and `AgentSwarm` class, so their public names and instance behavior remain stable. The method groups preserve the original method bodies and decorators. The CLI conversation class uses small state accessors for the shared context-percentage value.

## Browser assets and packaging

The web server assembles the separate HTML, CSS and JavaScript assets into the same self-contained HTML response it served previously. `pyproject.toml` includes the internal Python packages and static assets in wheels, so an installed build does not depend on the source checkout being present.
