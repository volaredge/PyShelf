# PyShelf 2026.5.2 插件开发指南

本期支持 SDK 1.0 的单页纯 Python 插件。主程序负责发现、信任确认、依赖检查、导航、后台任务和持久化。插件定义一个页面，或在其他插件使用它的服务时先完成初始化。

## 内置插件

首页、已安装依赖和虚拟环境是默认侧栏入口。其余 14 个内置功能通过 `plugins/<目录>/plugin.json` 和 `plugin.py` 注册。清单中的 `description` 用于首页、搜索、插件详情、功能控制和侧栏提示。建议用一句话说明输入、主要操作和结果。

内置插件使用固定的页面编号以兼容已有导航。部分内置插件通过内部接口复用应用的页面、任务队列、设置选项卡或传输对话框。应用会保留清单草稿和仍有回调的内置页面。外部插件请使用下方公开的 SDK 1.0 单页接口。

## 先试跑示例

在源码根目录执行以下命令。构建时只解析描述文件和检查 Python 语法，不导入插件。

```powershell
python -B -X utf8 scripts/build_plugin.py examples/environment_summary
```

将 `dist/plugins/demo.environment-summary-1.0.0.pysplugin` 拖入 PyShelf。在确认框核对 ID、版本、来源和权限，确认后进入「环境管理 → 环境摘要」。示例读取当前环境，列出被其他包引用最多的 20 个依赖。双击一行可跳到已安装包详情。

- [示例描述文件](../examples/environment_summary/plugin.json)
- [示例源码](../examples/environment_summary/plugin.py)
- [SDK 公共接口](../pyshelf/sdk.py)
- [插件测试](../tests/test_plugins.py)

## 发布到插件仓库

[插件仓库](../plugin-repository/)提供独立插件的安装包。维护者在项目根目录执行以下命令，先审查源代码并用测试环境安装试用。工具只在本地检查清单、版本和 Python 语法，不执行插件代码，也不会自动推送。

```powershell
# 从源码目录构建并入库。发布自己的插件时替换目录名
python -B -X utf8 scripts/plugin_repository.py --add examples/top_level

# 也可以直接加入已打包的文件
python -B -X utf8 scripts/plugin_repository.py --add dist/plugins/demo.environment-summary-1.0.0.pysplugin

# 检查安装包路径、下载表、版本索引与校验值是否一致
python -B -X utf8 scripts/plugin_repository.py --check
```

- 安装包存放在 `plugin-repository/packages/<插件 ID>/`。每次发布新版本请提高 `plugin.json` 中的 `version`。重复入库时保留原包，同版本内容变化会被拒绝。换行符也会影响内容摘要。
- `--add` 自动刷新下载表、`index.json` 和 `SHA256SUMS.txt`。如需手动整理历史文件，核对变动后运行不带参数的 `python scripts/plugin_repository.py` 重新生成目录。自定义下载页说明放在 `<!-- catalog -->` 上方。
- 索引的 `plugins` 数组按 ID 分组，同一 ID 按版本从高到低排列。`path` 相对 `index.json` 所在目录，`sha256` 校验完整下载文件，`content_sha256` 对应客户端显示的内容摘要。
- 复核 Git 变更，将 `plugin-repository/` 和相关源码一起提交到发布分支并推送。用户打开 GitHub 上的目录即可下载。不要把 `plugins/` 中的内置入口重打包分发。

## 创建一个插件

新建一个目录，放入以下两个 UTF-8 文件。`plugin.json` 可以从下方开始。

```json
{
  "id": "acme.hello",
  "name": "本地环境信息",
  "version": "1.0.0",
  "description": "显示当前环境中可见的发行包数量。",
  "api_version": "1.0",
  "requires_pyshelf": ">=5.0,<6",
  "entry": "plugin:Extension",
  "group": "tools",
  "icon": "puzzle-outline",
  "permissions": ["environment.read"],
  "dependencies": {}
}
```

接下来编写 `plugin.py`。

```python
from pyshelf.sdk import Plugin, PluginPage, label


class MyPage(PluginPage):
    def __init__(self, context):
        super().__init__(context, "本地环境信息", "使用当前解释器最近一次扫描的结果。")
        self.count = label("", 16)
        self.v.addWidget(self.count)
        self.v.addStretch()

    def refresh(self):
        self.count.setText(f"当前环境有 {len(self.host.packages)} 个包")


class Extension(Plugin):
    def create_page(self):
        return MyPage(self.context)
```

用 `python scripts/build_plugin.py <目录>` 打包。默认写入 `dist/plugins`，可用 `--output` 指定目录。也可以在「插件管理 → 插件目录」中新建一个子目录，直接放入两个文件，点击「重新扫描」。新发现的本地插件需要先确认信任。

## 描述文件约定

- ID 使用小写点分名称，例如 `acme.hello`。`pyshelf.*` 保留给内置插件。同一 ID 只能出现一次。
- `version` 使用 PEP 440 版本号。`requires_pyshelf` 的每条约束单独判断。以四位年份开头的版本与完整发布号比较，如 `>=2026.5.1`。原有 `>=5.0,<6` 继续与大版本和小版本组成的 `5.1` 比较。`api_version` 为字符串 `"1.0"`。
- `group` 可选 `projects`（项目工作区）、`packages`（依赖管理）、`environment`（环境管理）、`offline`（离线部署）、`tools`（更多工具）。图标使用 QtAwesome 的 mdi6 图标名，省略前缀。
- `dependencies` 声明插件 ID 与版本范围，如 `{"acme.provider": ">=1,<2"}`。缺少依赖、版本不匹配、停用或循环引用都会阻止加载。
- 插件包为 ZIP，根目录只能有 `plugin.json` 和 `plugin.py`，分别不超过 32 KiB 和 1 MiB。压缩包最大 2 MiB，支持存储和 Deflate 压缩。不支持额外资源、子模块、DLL 或自动安装第三方依赖。

## 生命周期

1. 发现时读取描述文件和源文件字节，生成内容摘要。用户确认的信任记录关联插件 ID 和内容摘要，文件变化后要重新确认。
2. 首次打开或被依赖时，先加载依赖，再调用 `Extension()`、`on_load(context)`、`on_enable()`。重写 `on_load` 时调用 `super().on_load(context)`。
3. 首次打开页面时调用 `create_page()`，返回未设置父对象的 QWidget。页面可选实现 `refresh()` 和 `open_params(**params)`。再次进入时复用页面并刷新。使用 `PluginPage` 时 `self.host` 指向插件上下文。
4. 停用时先处理依赖它的插件，随后调用 `on_disable()` 和 `on_unload()`。宿主清理已登记的事件、服务、关联按钮与页面。自行创建的资源、全局信号和进程须由插件释放。Qt 定时器应绑定页面生命周期。
5. 重新扫描会释放已加载的插件，再按需创建页面。请先保存插件页面中的临时数据。插件任务运行时等待任务结束再切换。

## SDK 速查

| 调用 | 用途 |
| --- | --- |
| `context.interpreter`、`packages`、`current`、`scan_id` | 获取解释器、扫描数据、当前选中包和扫描序号。将包数据视作只读 |
| `context.navigate("acme.hello", **params)` | 通过插件 ID 导航，返回是否成功。核心页面可使用 `library`、`settings`、`home` 等功能键 |
| `context.show_package(key)` | 跳转到当前环境中的指定包 |
| `context.read(key, default)`、`save(key, value)` | 按插件 ID 保存可 JSON 序列化的数据 |
| `context.subscribe(event, callback)` | 订阅环境和插件事件，回调接收一个参数 |
| `context.provide(name, value)`、`service(plugin_id, name)` | 注册服务或获取已声明依赖的服务 |
| `context.history(term, exe)`、`show_logs()` | 读取操作历史和查看当前会话日志 |
| `context.tell(message)`、`offline` | 显示状态消息、读取完全离线状态 |
| `PluginPage.run(fn, done, title, log=False)` | 在后台运行无参函数，成功后在界面线程调用 `done(result)`。后台函数不能直接操作界面和 SQLite |

目前宿主发布 `environment.changed`、`environment.scanned`、`offline.changed`、`plugin.enabled` 和 `plugin.disabled`。前两个事件携带解释器路径或空值，离线事件携带布尔值，插件事件携带插件 ID。尚未加载的插件不会接收历史事件，创建页面时应主动读取当前状态。

## 信任和离线边界

- 支持声明 `environment.read`、`history.read`、`logs.view`、`task.submit`、`cache.manage`、`network`。开启完全离线模式后，声明 `network` 的插件暂停使用。
- 主程序与插件在同一 Python 进程中运行。权限声明用于提示和 SDK 调用检查，无法限制插件自行调用系统或网络 API。只安装已审查的代码。内容摘要用于检测变化，不能证明发布者身份。
- 不支持在线市场、自动升级、数字签名验证或不可信代码隔离。加载、页面刷新和事件分发中捕获到的异常会显示在插件管理中。进程崩溃、任意 Qt 回调错误和阻塞主线程的代码仍有可能影响应用。
- 若启动异常，运行 `.\dist\PyShelf.exe --safe-mode` 或 `python main.py --safe-mode` 跳过插件执行。退出程序后将问题扩展移出用户插件目录，再正常启动。
