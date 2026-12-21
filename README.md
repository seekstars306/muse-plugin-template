# Muse Launcher Plugin Template

[Muse Launcher](https://github.com/seekstars306/muse-launcher) 官方扩展插件模板仓库。  
开发者可以点击右上角 **Use this template** 创建自己的独立插件仓库，**完全无需同步其他插件的源码**，通过 GitHub Release + 审核 PR 即可上架到官方在线插件库。

## 1. 快速开始（本地开发）

1. 点击 **Use this template** 创建你的插件仓库，克隆到本地。
2. 编辑 `manifest.json`（修改 `id`、`name`、`author`、`version`、`platform`、`thumbnail`、`permissions`）与 `index.html`，并替换根目录的 `thumbnail.png`（推荐 `16:9` 比例如 `800×450` / `640×360`，PNG/JPG/WebP，≤ 512 KB，用于插件市场封面与已安装卡片预览）。
3. 启动本地静态服务并打开 `dev-harness.html` 即可在浏览器中模拟 `MusePluginHost`（含手机/桌面视口切换、流式回复、模拟存档与调用日志）：
   ```bash
   python3 -m http.server 8000
   # 浏览器访问 http://localhost:8000/dev-harness.html
   ```

## 2. 一键打包与发布 GitHub Release

开发完成后：

1. 更新 `manifest.json` 中的 `version`（语义化版本号，例如 `1.0.0`）。
2. 本地测试校验与打包：
   ```bash
   python3 scripts/pack_release.py
   ```
   打包脚本会自动排除 `dev-harness.html`、`README.md`、`scripts/` 等开发文件，生成确定性压缩包 `dist/<id>-v<version>.zip` 与 `dist/registry-entry.json`。
3. 推送与版本一致的 Git Tag 触发自动发版：
   ```bash
   git add -A && git commit -m "release: v1.0.0"
   git push origin main
   git tag v1.0.0 && git push origin v1.0.0
   ```
   GitHub Actions（`.github/workflows/release.yml`）会自动构建、上传 Release 资产，并在 Release 说明中生成现成的 `registry/<id>.json` 内容。

## 3. 提交审核上架到官方商店

1. Fork [seekstars306/muse-launcher-plugins](https://github.com/seekstars306/muse-launcher-plugins)。
2. 仅新增或更新 `registry/<你的插件id>.json`（**不要手动修改 `index.json`**）。
3. 提交 Pull Request：
   - CI 会自动下载你的 Release `.zip`，校验 `SHA-256`、`sizeBytes`、路径安全、`manifest.json` 一致性及内联 JS 语法；
   - 维护者审核通过并合并 PR 后，官方商店 `index.json` 会自动刷新，所有用户即可在 Muse Launcher 内一键在线安装/更新。

## Bridge v1 接口速查

插件运行在主程序隔离沙箱 WebView（`https://plugin-<id>.muse.local/`）中，按 `manifest.json` 声明的权限通过 `window.MusePluginHost` 与宿主交互：

- `MusePluginHost.getContext()`：同步获取 `{ fuelMode: 'live' | 'demo', accountName, accountLoggedIn }`；
- `MusePluginHost.sendTurn(prompt, { newChat, stopMarker, onChunk })`（需 `muse.fuel`）：调用用户选定的 Muse 账号完成流式对话；
- `MusePluginHost.storage.get(key) / set(key, val) / remove(key) / clear()`（需 `storage`）：插件独立持久化存储；
- `MusePluginHost.stt.isAvailable() / start(callbacks) / stop()`（需 `stt`）：原生语音听写；
- `MusePluginHost.tts.*`（需 `tts`）：原生系统语音播报。

## 🙏 致谢与相关链接

特别感谢 **[LINUX DO](https://linux.do/)** 社区以及各位佬友在插件开发与生态讨论中给予的灵感、测试与支持！

- [LINUX DO](https://linux.do/) — 交流、讨论与反馈社区
- [Muse Launcher Plugins Registry](https://github.com/seekstars306/muse-launcher-plugins) — 官方扩展插件商店索引库
- [Muse Launcher for Android](https://github.com/seekstars306/muse-launcher) — Android 版客户端
- [Muse Launcher for Windows](https://github.com/seekstars306/muse-launcher-windows) — Windows 桌面版客户端
- [Muse Launcher for iOS](https://github.com/seekstars306/muse-launcher-ios) — iOS / iPadOS 原生客户端
