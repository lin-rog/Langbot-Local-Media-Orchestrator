# Local Media Orchestrator for LangBot

Adds context-safe image understanding and guarded local ComfyUI generation. Vision becomes a structured observation for the current turn. Drawing uses a file queue shared with a Windows worker, so no bridge port is exposed to the LAN.

## Requirements

- LangBot 4.3 or later. Docker deployments must bind-mount one Windows queue directory to `bridge_shared_dir`.
- Vision: an OpenAI-compatible multimodal API URL, key, and model. Images and accompanying text are sent to that provider.
- Drawing: Windows 10/11, Python 3.11+, a working local ComfyUI API, compatible model files, and `windows_bridge/bridge_worker.py`.
- The included worker builds an Anima/Qwen-style graph using `UNETLoader`, model-only LoRAs, `CLIPLoader`, `VAELoader`, `KSampler`, and `SaveImage`. Other workflows require adaptation.

No API key, workflow, checkpoint, encoder, VAE, LoRA, generated image, or queue content is bundled.

## Direct drawing

```text
!localdraw (prompt) (character LoRA weight) (1024x1024)
```

Append `--normal` for a non-character image. This path is isolated from chat history. If CJK compilation is enabled, only command text is sent to the selected prompt model in a stateless request.

## Model-initiated drawing

Add `generate_local_image` to the pipeline. The chat model can then call it when the user asks to see or generate an image. A separate stateless call compiles diffusion prompts; those prompts are not written into conversation history.

## Windows worker setup

1. Copy `windows_bridge` to a stable directory.
2. Copy `bridge_config.example.json` to `bridge_config.json`; set queue, ComfyUI, and model paths/names.
3. Bind-mount Windows `shared_root` into the container and set `bridge_shared_dir` to that container path.
4. Test interactively:

   ```powershell
   python .\bridge_worker.py --config .\bridge_config.json
   ```

5. Optionally install the hidden logon task in elevated PowerShell:

   ```powershell
   .\install_bridge_task.ps1 -BridgeDirectory "C:\LangBotBridge\ComfyBridge" -Pythonw "C:\Python311\pythonw.exe"
   ```

Uninstall it with:

```powershell
Unregister-ScheduledTask -TaskName "LangBot-ComfyUI-Bridge" -Confirm:$false
```

The media and Irodori workers may share one GPU lock file.

See [PRIVACY.md](PRIVACY.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), and the [Simplified Chinese guide](readme/README_zh_Hans.md).

## License

MIT. Model and workflow licenses remain the operator's responsibility.
