# PyShelf 插件仓库

这里存放可单独下载和安装的 PyShelf 扩展。需要支持插件的 PyShelf 5 系列，目前使用 SDK 1.0。内置工具随主程序提供，在「插件管理」启用即可。

[版本索引](index.json) · [文件校验值](SHA256SUMS.txt) · [全部安装包](packages/) · [发布指南](../docs/PLUGIN_DEVELOPMENT.md#发布到插件仓库)

## 下载与安装

1. 在下表点击「下载」。如果浏览器打开文件预览，点击 **Download raw file**。请保留 `.pysplugin` 后缀，无需解压。内网部署时，在联网电脑下载后将文件和校验值一起带入。
2. 用 PowerShell 运行 `Get-FileHash .\文件名.pysplugin -Algorithm SHA256`，与 [SHA256SUMS.txt](SHA256SUMS.txt) 核对。安装窗口显示的内容摘要仅涵盖清单和源码，对应 [index.json](index.json) 中的 `content_sha256`，与整包的 `sha256` 不同。
3. 将文件拖入 PyShelf，或在「设置中心 → 插件管理 → 安装本地插件」选择文件。核对来源、版本和权限后再确认信任。同一 ID 只能安装一个版本，升级或回退时先移除已安装的版本。
4. 选择解释器，按 `F5` 扫描，再从对应菜单打开插件。使用「顶层依赖」时，项目代码仍可能直接引用表中的包，请勿据此直接卸载。

插件会在主程序进程中执行。校验值只能用于检查文件完整性，无法验证作者身份。安装前请检查包内的 `plugin.json` 和 `plugin.py`。本仓库中的插件通过手动下载分发，客户端不会自动联网更新。

源码示例见[环境摘要](../examples/environment_summary/)和[顶层依赖](../examples/top_level/)。核对历史版本请以对应安装包内的文件为准。

## 可用版本

<!-- catalog -->

| 插件 | 菜单 | 功能说明 | PyShelf / SDK | 权限 | 下载 |
| --- | --- | --- | --- | --- | --- |
| **环境摘要**<br>`demo.environment-summary` | 环境管理 | 插件开发示例。列出当前解释器中被引用最多的包，支持一键查看详情。 | `>=5.0,<6` / 1.0 | environment.read | [下载 1.0.0](./packages/demo.environment-summary/demo.environment-summary-1.0.0.pysplugin?raw=true) |
| **顶层依赖**<br>`tools.top-level` | 依赖管理 | 列出当前环境中未被其他包引用的本地依赖，排除从公共环境继承的包，支持搜索与双击查看详情。 | `>=5.0,<6` / 1.0 | environment.read | [下载 1.0.0](./packages/tools.top-level/tools.top-level-1.0.0.pysplugin?raw=true) |
