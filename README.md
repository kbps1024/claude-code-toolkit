# Claude Code Toolkit for Windows

一个独立的 Windows 小控制台，用于切换工作目录、通过 PowerShell 打开 Claude Code 的项目会话列表、检查本机 CLI 连接，以及按站点清理浏览器数据。它不是 Anthropic、Net.Coffee 或各浏览器厂商的官方产品。

## 启动

1. 安装带 `tkinter` 的 Python 3，并确保 `pythonw.exe` 在 PATH 中；另外安装 Claude Code CLI，让 `claude.exe` 可通过 PATH 或用户目录下 `.local\bin\claude.exe` 找到。
2. 下载并解压完整源码。在 PowerShell 中进入解压目录，运行 `./Launch-Panel.cmd`，或在资源管理器里双击它。
3. 在控制台的「工作目录」中添加并命名项目。选中项目后，点「检测网络并启动」。通过检查后，新 PowerShell 会在该目录运行 `claude --resume`。不自动确认 Claude 的工作区信任提示。

可分别检查网页和默认 CLI API 的出口，不必启动 CLI。多次启动可产生多个实例；「结束全部 CLI 并确认断连」会结束识别到的本机实例和子进程，不弹确认。先保存工作。它不停止浏览器、其他客户端或远程任务。

## 浏览器站点清理

- **不安装扩展**：在控制台点「清理浏览器」→ 勾选已检测到的浏览器 → 二次确认 → 在打开的浏览器原生设置中删除站点数据。控制台不会把打开设置误报为清理成功。
- **Chrome / Edge**：在 `chrome://extensions` 或 `edge://extensions` 开启开发者模式，选择「加载已解压的扩展程序」，选中 `extensions/Chrome-Edge` 并保留该目录。在当前个人资料的浏览器工具栏打开扩展并二次确认，不必打开设置页。
- **Firefox**：仓库中的扩展是未签名开发版。通过 `about:debugging#/runtime/this-firefox` 的「临时载入附加组件」选 `extensions/Firefox/manifest.json`。重启后需重新载入；持久安装需要 Mozilla 签名。可以始终选择手动模式。

扩展独立运行，不从桌面控制台远程触发。它不联网，不读取 Cookie 值，只在用户确认后向浏览器请求清理当前个人资料内的指定 Claude / Anthropic 域名。建议先关闭相关标签页；其他个人资料、名单以外子域以及特殊容器如仍保留数据，可在浏览器设置中处理。不会删除浏览历史、保存的密码或云端聊天；浏览器返回成功也不等同于撤销服务器端会话。

## IP 评分来源与隐私

感谢 **[Net.Coffee](https://net.coffee/)**（上游页面 `author` 元数据中的作者），以及其 **[Claude AI IP 检测](https://ip.net.coffee/claude/)** 服务。本站的 Trust Score 是 Net.Coffee 提供的第三方数据，不是 Claude 官方的登录、地区或风控结论。仓库没有转载其网页代码、素材、数据库或评分结果，也不声称得到授权背书。

仅在你主动请求网络检测时，控制台向 `claude.ai` 或 `api.anthropic.com` 的 HTTPS trace 路径查询所见出口 IP，再把这个公网 IP 发送给 Net.Coffee 的站点评分端点。不会附带 Claude 登录凭证或对话。若不希望向第三方发送 IP，请不要使用网络检测；手动打开浏览器清理设置或在浏览器中使用扩展不会执行此评分查询。站点评分端点并非本项目提供的公共 API，可能变化或限流。请遵守上游条款，不要用于批量或高频查询。

评分缺失、出口不是公网 IPv4 或分数不高于 80 时，启动不会放行。检测结果只是一次网络路径采样；Clash 等按应用或域名分流、CLI 的单独代理和其他模型后端都可能改变它的实际出口。
