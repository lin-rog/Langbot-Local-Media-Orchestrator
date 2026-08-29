# 本地视觉绘图协调器

## 链路

1. 图片消息由启航的 `gemini-3.5-flash` 分析。
2. 图片带文字时，原文字仍保持为 `user` 消息；视觉结果以只对当前回合有效的结构化 `system` 观察传给 DeepSeek。
3. 纯图片时，视觉结果同样是结构化观察，并明确告诉 DeepSeek 用户没有附带文字。
4. 视觉描述不会伪装成用户消息，也不会单独写入聊天记录。

## 两种绘图方式

- `!stu (提示词) (GDC权重) (尺寸)`：完全绕过模型。默认人物图、GDC 0.60、默认尺寸。可追加 `--normal` 强制普通图。
- `generate_local_image` 工具：当前聊天 DeepSeek 只提交一段精简、自包含的绘图意图。插件再调用 WebUI 选择的 DeepSeek 模型做一次无状态提示词整理，完整正负提示词不写入聊天历史，也不创建新的 QQ 会话。

人物图自动添加 `GDCqw` 和固定画风，使用 Turbo 0.15 + GDCqw 0.60。普通图不添加 `GDCqw`，使用 Turbo 0.30 + GDCqw 0。

## Windows 绘图桥

LangBot 插件位于 Linux Docker 容器，无法直接启动 Windows 程序。因此 `windows_bridge/bridge_server.py` 必须在 Windows 上运行：

1. 将 `bridge_config.example.json` 复制为 `bridge_config.json`。
2. 把 `token` 改成较长随机值，并把同一值填入插件 WebUI 的“绘图桥令牌”。
3. Docker Compose 将 `D:/LB/ComfyBridge/queue` 挂载为插件容器内的 `/app/data/comfy_bridge`。
4. 以 PowerShell 运行 `install_bridge_task.ps1 -BridgeDirectory <windows_bridge目录>`，注册登录时隐藏启动的计划任务。
5. 插件与 Windows 进程只通过该本地目录交换任务、状态和图片；不监听任何局域网端口。ComfyUI 本身也仅监听 `127.0.0.1:8188`。

## 流水线

安装后先在插件配置中选择“绘图提示词整理模型”，再在流水线“扩展集成”中加入本插件的 `generate_local_image` 工具。若不加入，`!stu` 和识图仍可工作，但模型不会自主绘图。

## 忙碌与失败

- 本地绘图开始后，会话进入忙碌状态。此时新消息在 `PersonMessageReceived` 阶段被阻止，不进入模型上下文，只回复 WebUI 中设置的固定忙碌消息。
- 默认生成截止时间为 180 秒。生成完成后，发送阶段仍保持忙碌。
- 图片发送调用会直接返回成功或异常；只有明确异常才重试，避免无法确认时盲目重发造成重复图片。默认最多发送三次，间隔约 3 秒、10 秒。
- 成功发送或最终失败后才解除忙碌锁。
