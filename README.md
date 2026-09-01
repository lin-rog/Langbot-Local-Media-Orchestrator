# Local Media Orchestrator for LangBot

Adds context-safe image understanding and guarded local ComfyUI generation. Vision becomes a structured observation for the current turn. Drawing uses a file queue shared with a Windows worker, so no bridge port is exposed to the LAN.

## Requirements

- LangBot 4.3 or later. Docker deployments must bind-mount one Windows queue directory to `bridge_shared_dir`.
- Vision: an OpenAI-compatible multimodal API URL, key, and model. Images and accompanying text are sent to that provider.
- Drawing: Windows 10/11, Python 3.11+, a working local ComfyUI API, compatible model files, and `windows_bridge/bridge_worker.py`.
- The Windows worker accepts any ComfyUI **API-format** workflow whose runtime inputs can be identified by node ID and input name.
- Two sanitized Anima examples are included: an editable UI workflow and the API-format template used by the worker. They contain no private character/style LoRA.

No API key, checkpoint, encoder, VAE, LoRA file, generated image, or queue content is bundled.

## Direct drawing

```text
!localdraw (prompt) (character LoRA weight) (1024x1024)
```

Append `--normal` for a non-character image. This path is isolated from chat history. If CJK compilation is enabled, only command text is sent to the selected prompt model in a stateless request.

## Model-initiated drawing

Add `generate_local_image` to the pipeline. The chat model can then call it when the user asks to see or generate an image. A separate stateless call compiles diffusion prompts; those prompts are not written into conversation history.

## Windows worker setup

1. Copy `windows_bridge` to a stable directory.
2. Copy `bridge_config.example.json` to `bridge_config.json`; set the queue and ComfyUI paths.
3. Keep the included `workflows/anima_text_to_image_api.json`, or export your own workflow with **Save (API Format)** and set `workflow_template` to it.
4. Configure `workflow_bindings` so request fields are written to the correct node inputs. `workflow_static_inputs` can replace model, VAE, LoRA, sampler, scheduler, or other constant values without editing the template.
5. Bind-mount Windows `shared_root` into the container and set `bridge_shared_dir` to that container path.
6. Test interactively:

   ```powershell
   python .\bridge_worker.py --config .\bridge_config.json
   ```

7. Optionally install the hidden logon task in elevated PowerShell:

   ```powershell
   .\install_bridge_task.ps1 -BridgeDirectory "C:\LangBotBridge\ComfyBridge" -Pythonw "C:\Python311\pythonw.exe"
   ```

Uninstall it with:

```powershell
Unregister-ScheduledTask -TaskName "LangBot-ComfyUI-Bridge" -Confirm:$false
```

The media and Irodori workers may share one GPU lock file.

## Workflow customization

`workflow_bindings` maps fields produced by LangBot to ComfyUI node inputs. Supported runtime fields are `positive`, `negative`, `width`, `height`, `seed`, `filename_prefix`, `base_lora_weight`, and `style_lora_weight`. Unmapped fields are ignored.

For example, after adding an optional style LoRA node to your own API workflow:

```json
"style_lora_weight": {"node": "24", "input": "strength_model"}
```

The plugin does not contain a private LoRA name or trigger word. A UI-format workflow is included only for visual editing; the worker must receive the corresponding API-format export.

See [PRIVACY.md](PRIVACY.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), and the [Simplified Chinese guide](readme/README_zh_Hans.md).

## License

MIT. Model and workflow licenses remain the operator's responsibility.
