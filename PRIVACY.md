# Privacy

This plugin has no independent telemetry service.

For image understanding, the received image and any accompanying user text are
sent to the OpenAI-compatible vision API configured by the administrator. The
selected provider's privacy, retention, and billing terms apply.

For automatic drawing, a compact drawing intent is sent to the LangBot chat model
selected as the prompt compiler. The compiled positive and negative prompts are
not appended to the normal chat transcript.

ComfyUI jobs, status files, and generated images are exchanged through the
administrator-configured local shared directory. The Windows bridge connects only
to the configured local ComfyUI endpoint by default. Generated images are sent
through the configured messaging platform.

API keys, actual bridge configuration, workflow files, model weights, generated
media, and queue state are not included in the plugin package.
