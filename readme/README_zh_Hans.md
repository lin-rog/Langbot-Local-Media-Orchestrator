# LangBot 本地视觉绘图协调器

为 LangBot 提供当前回合安全识图和本机 ComfyUI 绘图。识图结果作为只对当前回合有效的结构化观察注入；绘图通过 Docker 与 Windows 共同挂载的文件队列交接，不开放局域网桥接端口。

## 前置条件

- LangBot 4.3 或更高版本；Docker 部署需把一个 Windows 队列目录挂载到 `bridge_shared_dir`。
- 识图：OpenAI 兼容的多模态 API 地址、Key 和模型。图片及随图文字会发送给该服务商。
- 绘图：Windows 10/11、Python 3.11+、可通过本机 API 调用的 ComfyUI、兼容模型和 `windows_bridge/bridge_worker.py`。
- 当前 worker 固定构建 Anima/Qwen 风格节点图，使用 `UNETLoader`、两个模型 LoRA、`CLIPLoader`、`VAELoader`、`KSampler` 和 `SaveImage`；其他工作流需自行适配。

插件不包含 API Key、工作流、模型、文本编码器、VAE、LoRA、生成图片或真实队列数据。

## 两种绘图方式

```text
!localdraw (提示词) (角色 LoRA 权重) (1024x1024)
```

普通图追加 `--normal`。该路径不读取聊天上下文；若开启中文整理，只把命令文字单独发给所选提示词模型，调用无会话状态。

模型自主绘图需把 `generate_local_image` 工具加入流水线。当用户明确要求画、生成或展示图片时，对话模型可调用它。扩散提示词由单独的无状态调用整理，不写入聊天历史。

## Windows worker

1. 把 `windows_bridge` 复制到固定目录。
2. 将 `bridge_config.example.json` 复制为 `bridge_config.json`，填写队列、ComfyUI 路径和模型名。
3. 将 Windows `shared_root` 挂载到容器，并让 WebUI 的 `bridge_shared_dir` 指向容器路径。
4. 先前台测试：

   ```powershell
   python .\bridge_worker.py --config .\bridge_config.json
   ```

5. 验证后可在管理员 PowerShell 安装隐藏任务：

   ```powershell
   .\install_bridge_task.ps1 -BridgeDirectory "C:\LangBotBridge\ComfyBridge" -Pythonw "C:\Python311\pythonw.exe"
   ```

卸载任务：

```powershell
Unregister-ScheduledTask -TaskName "LangBot-ComfyUI-Bridge" -Confirm:$false
```

与 Irodori 共用显卡时，可让两个 worker 使用同一个 `gpu_lock_file`。数据流见 [PRIVACY.md](../PRIVACY.md)，第三方许可见 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)。
