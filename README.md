# Local Media Orchestrator

LangBot plugin that keeps image understanding and local ComfyUI generation coordinated with one chat session.

- Vision descriptions are injected as a current-turn system observation. They never replace or merge into the user's text.
- `!stu` bypasses every model and never enters model conversation history.
- The `generate_local_image` tool lets the current text model decide when to draw and compose positive/negative prompts.
- While a local job is generating or sending, new messages are intercepted before LangBot adds them to model history.
- A Windows bridge starts the ComfyUI backend when necessary and exchanges jobs with Docker through a mounted local directory; no LAN port is opened.

See `readme/README_zh_Hans.md` for installation and behavior details.
