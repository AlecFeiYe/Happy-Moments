# 幸福日记

简体中文 · [English](README.en.md)

今天，有没有一个想记住的幸福时刻？在这本本地日记里，每段经历只记一次。可以独处，也可以写下每个在场的人带给你的幸福感。点开关系图里的时刻或人物，就能回看一起度过的点滴。

幸福日记是一款可以离线使用的本机应用。无需注册账号。日记保存在电脑上的 SQLite 数据库里。

当前版本的应用界面为简体中文。

## 开始使用

### Windows 64 位

在 GitHub Releases 下载 `Happy-Moments-v0.1.0-windows-x64.exe`，保存到电脑后双击。启动窗口会打开浏览器里的日记。可从启动窗口重新打开日记或查看数据文件夹，也可在这里退出。可执行文件已包含所需运行环境。首次使用会在本机创建空白日记。

### 从源码运行

先安装 **Python 3.10 或更新版本**。Windows 安装时建议勾选将 Python 添加到 PATH。

**Windows：**解压整个文件夹，首次双击 `run.bat`。它会创建 `.venv`、安装依赖，并在程序文件夹中生成带图标的 **“幸福日记”快捷方式**，然后打开浏览器。以后双击该快捷方式即可启动，控制台窗口会最小化；也可继续使用 `run.bat`。快捷方式不会自动放到桌面。

升级后双击 `run.bat`，即可在程序文件夹中生成“幸福日记”快捷方式。分发压缩包不包含绑定本机路径的快捷方式；解压或换电脑后运行一次 `run.bat`，会根据新位置生成快捷方式。

**macOS / Linux：**在程序文件夹打开终端，运行：

```sh
bash run.sh
```

启动窗口会显示浏览器地址：默认优先使用 `http://127.0.0.1:5000`，若端口不可用则自动改用附近可用端口。使用期间保留启动窗口；结束时在该窗口按 `Ctrl+C`。通过快捷方式启动时，可从任务栏展开最小化的启动窗口。关闭浏览器标签页不会停止程序。

也可以手动安装、启动。在程序文件夹执行：

```powershell
# Windows PowerShell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

```sh
# macOS / Linux
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

以下命令示例中的 `python` 均指上述虚拟环境中的 Python。启动参数：

```sh
python app.py --port 5001
python app.py --no-browser
```

指定端口后，使用启动窗口打印出的地址。`--no-browser` 只关闭自动打开浏览器功能。

## 记录规则

| 字段 | 规则 |
| --- | --- |
| 日期 | 新建时默认使用电脑本地当天日期，可在记录时修改；保存为 `YYYY-MM-DD` 字符串。 |
| 标题 | 选填，最多 100 字。留空时显示在场人的姓名，多人并列。独处时从正文提炼短名。随时可以手动命名。 |
| 和谁一起？ | 可以添加多人，为各自写下最多 10,000 字的感受，也可以只记录在场。 |
| 幸福感 | 选填，可填正整数。隐私模式开启时，所有填过数值的记录都会显示对应感受词。关闭隐私模式后，页面显示原数值。 |
| 描述 | 必填字符串，最多 10,000 个字符；保存时去掉首尾空白。 |

输入新姓名时，程序会去掉首尾空白，并保留首次保存的写法。用于匹配的姓名经过 Unicode NFKC 规范化及 `casefold()` 处理。例如，`Alice`、`alice` 和 ` Alice ` 会归入同一人的记录。

填写人物时，可以从已有名单中选择，也可以直接输入姓名。在同一时刻中，每个人只能填写一次。

编辑时可以修改正文、日期、标题，或补记、移除参与者。修改后日历、人物页和关系图会同步反映新内容。删除事件会一并移除本次的参与记录，原有人名仍可继续使用。

## 页面结构

- **首页**显示按本地日期轮换的「今日一语」、时刻和人物数量、总幸福感，以及主要页面入口。
- **看板**把幸福感排名、幸福感分布和按人物统计放在数据概览的第一排，下面是最近和特别的时刻，再往下可以按人物回顾。
- **每天的幸福感**在看板词云下方可切换查看最近 7、30 或 365 天的每日合计和记录条数。点击折线图可打开对应日期的日历。首页和看板的总幸福感与这张图都计入私密时刻。
- **记下的幸福感**按记录次数回顾。每个时刻里，写了感受或选了幸福感的参与者各算一次，独处的日记也算一次。人物页会从关于这个人写下的话中提取感受词，同一个词在同一时刻只计一次。
- **幸福日历**提供周、月、年视图。单击查看当天记录，双击以选中日期新建记录。
- **记下这一刻**可以新建一条幸福时刻记录。日期默认今天，标题可直接填写。页面会随着输入的幸福感数值调整颜色。
- **关系图**用暖金色显示事件的幸福感，绿色显示人物的总幸福感。隐私模式下图中只显示事件名称，绿色圆点保留连线。
- **看板详情**可从数据概览展开全部幸福感排名、最近的时刻与特别的时刻，也可打开按人物统计的幸福感分布图。
- **幸福词云**从日记正文和个人感受中识别积极词语。看板最多显示 30 个词，点击可阅读原文片段。一个词出现过的时刻越多，字号越大，同一时刻内重复出现只计一次。
- **隐私模式**每次启动应用时默认开启。记录或编辑时可勾选「设为私密」，也可在时刻详情页设置。模式开启时，私密时刻保留姓名、日期和对应感受词，以模糊占位遮挡正文。词云和搜索使用当前可见的内容。
- **幸福感区间**可从隐私模式旁的「编辑模式」进入。每段的最高值含在这段内，下一段从后一个整数开始，最后一段无上限。
- **时间轴 PDF**从人物主页导出，按日期从早到晚呈现共同经历、幸福感和你对该人物写下的感受。导出始终包含私密时刻的原文。Windows 默认使用系统中文字体。
- **按人物统计**按人物的总幸福感排列，**特别的时刻**按每个时刻的幸福感排列。私密时刻也计入排名。
- **最近的时刻**按日期从近到远显示全部记录，可分页浏览或修改记录。
- **按人物回顾**可查看与某人相关的时刻，也可进入该人物的日历。

日历中有记录的日期为绿色，没有记录的日期为灰色；单击日期可在当前日历下查看当天内容，双击日期可用那天的日期新建记录。

独处的时刻也计入日记条数，并参加「特别的时刻」排序。

## 备份与迁移

从当前正在使用的页面点击“下载数据库备份”，可取得整本日记的快照。恢复备份时请先核对页面底部的数据位置。文件名带 `before-v` 的文件保存升级前的数据库。

首次启动会自动创建 `kindness.sqlite3`。常用数据位置如下：

| 平台 | 数据文件夹 |
| --- | --- |
| Windows | `%LOCALAPPDATA%\HappyMoments` |
| macOS | `~/Library/Application Support/HappyMoments` |
| Linux | `~/.local/share/happy-moments`，如设置了 `XDG_DATA_HOME` 则使用它下面的 `happy-moments` |

已有源码版本会继续使用同目录下现存的 `data/kindness.sqlite3`。Windows 可执行版使用用户数据目录。用页面底部的“当前数据位置”确认实际使用的路径。

**备份：**使用页面上的数据库备份功能，或在当前应用地址后添加 `/backup`。程序通过 SQLite 备份接口生成一致的数据库副本，可在程序运行时下载。将下载的文件另存到备份位置；它包含所有人物和时刻记录。

**恢复：**

1. 在启动窗口退出。源码版可按 `Ctrl+C`。
2. 将当前数据文件夹里的 `kindness.sqlite3` 另存一份，保留恢复前的数据。
3. 将选定的 SQLite 备份复制到该数据文件夹，命名为 `kindness.sqlite3`，替换原数据库。
4. 重新启动程序，检查首页和个人记录。

不要在程序运行时直接替换数据库。使用自定义数据目录时，上述恢复操作应在该目录内进行。

**换电脑或从旧版切换到 Windows 可执行版：**在旧版本下载完整 SQLite 备份。在新版启动窗口找到数据文件夹，然后退出并按上面的步骤恢复。

**从旧版升级**时，程序会先创建 SQLite 备份，再更新到结构版本 5。原有人物、事件编号、日期、正文和分数会保留，已有时刻可逐条标记为私密。较早版本如有零或负数分数，程序会停止升级并提示先在旧版修正。

**导出**可用页面底部的 JSON 和 CSV 入口。JSON 的每个事件含完整 `participants` 数组。CSV 的每行是一个人在该事件中的记录，独处时保留一行。按 `entry_id` 可还原同一事件。每行的 `score` 为个人分，`event_score` 为事件总分，在多人行中重复。CSV 会在可能被电子表格当作公式的文本前添加单引号。完整恢复请使用 SQLite 备份。
隐私模式开启时，JSON 和 CSV 会遮挡私密时刻的内容。下载含私密时刻的完整数据库备份前，需要关闭隐私模式。

可通过 `KINDNESS_DATA_DIR` 环境变量指定数据目录，建议使用绝对路径。例如：

```powershell
# Windows PowerShell；仅对当前窗口有效
$env:KINDNESS_DATA_DIR = 'D:\KindnessData'
.\.venv\Scripts\python.exe app.py
```

```sh
# macOS / Linux
KINDNESS_DATA_DIR="$HOME/KindnessData" .venv/bin/python app.py
```

设置目录不会自动搬迁已有数据库。要更换数据目录，先停止程序，复制数据库到新目录，然后配置环境变量再启动。

数据保存在本机，数据库和备份没有加密。这个最小版本没有登录功能，供个人通过 `127.0.0.1` 使用，请勿将服务开放到局域网或公网。

## 简单设计

数据库的 `persons` 保存人名，`entries` 保存事件正文、标题、日期和可选独处分。`entry_participants` 关联事件与人物，并保存个人当次的评分、感受与显示顺序。

数据库保存填写的原始数值，并用它排序。隐私模式和人物时间轴 PDF 都按当前设置呈现感受词。

主要文件：

```text
Happy-Moments/
├── app.py              应用、数据库操作及启动入口
├── requirements.txt    Python 依赖
├── create_launcher.py  Windows 快捷方式生成脚本
├── desktop.py          Windows 可执行版启动窗口
├── run.bat             Windows 启动脚本
├── run.sh              macOS / Linux 启动脚本
├── templates/          页面模板
├── static/             本地样式、交互资源及 app-sunrise-bright.ico 图标
├── tests/              自动化测试
└── packaging/          源码归档与 Windows 打包脚本
```

安装依赖后，在程序文件夹中运行测试：

```sh
python -m unittest discover -s tests -v
```

依赖安装方式可参考 [Flask 官方安装文档](https://flask.palletsprojects.com/en/stable/installation/)。SQLite 的本地数据库访问和备份接口见 [Python sqlite3 官方文档](https://docs.python.org/3/library/sqlite3.html)。

## 开发与定制

在 Windows 上，从项目目录运行以下命令构建可执行文件和干净的源码包。数据、备份和本机快捷方式不参与打包。

```powershell
python -m pip install -r requirements.txt PyInstaller==6.22.3
.\packaging\build-windows.ps1
python packaging/archive-source.py dist/Happy-Moments-source.zip
```

发布时，将源码包解压后的项目提交到 GitHub。创建版本标签 `v0.1.0` 和对应的 Release，把 `dist/HappyMoments.exe` 按下载说明命名后附加到该版本。

后端使用 **Python 3.10+**，以 Flask 运行页面，以 ReportLab 在本机生成 PDF。依赖版本见 `requirements.txt`。数据库操作使用 Python 的 `sqlite3` 模块。前端使用 HTML、CSS 和原生 JavaScript。

Windows 快捷方式由 `create_launcher.py` 使用 Python 标准库调用系统 PowerShell / COM 生成，图标来自本地 `static/app-sunrise-bright.ico`，不增加 Python 依赖。每次运行 `run.bat` 都会更新快捷方式的路径；它只用于启动同一个本地网页应用。

请求流程为：**浏览器 → Flask 路由 → 参数校验 / SQLite → Jinja 模板 → HTML 页面**。代码、界面和数据都在本地，修改普通业务逻辑无需接入外部服务。

| 想修改什么 | 修改位置 |
| --- | --- |
| 页面布局、文字、表单 | `templates/` 下的 HTML 模板；共用布局和各页面可分别调整。 |
| 颜色、间距、字体、浏览器交互 | `static/` 下的 CSS / JavaScript；新增资源也放在本地。 |
| 保存规则、日期、去重、查询、导出 | `app.py` 内对应路由及辅助函数。 |
| 幸福感的文字对应规则 | 在看板编辑，默认规则位于 `journal_feelings.py`。 |
| 首页、看板、按人物统计与最近记录页面 | `app.py` 的对应路由及 `templates/` 下的页面模板，样式在 `static/`。 |
| 数据结构 | `app.py` 的 `SCHEMA`、`SCHEMA_VERSION` 与迁移逻辑；结构变化应同步提供已有数据库的迁移步骤。 |
| 数据目录、测试数据库 | `KINDNESS_DATA_DIR`，或传给 `create_app()` 的 `DATABASE` 配置。 |

主要路由如下，修改数据都通过 POST 提交；GET 用于读取页面或下载文件。

| 路径 | 方法与用途 |
| --- | --- |
| `/` | GET：首页。 |
| `/dashboard` | GET：总览看板；`?q=姓名` 搜索人名。旧日历查询会转到 `/calendar`。 |
| `/calendar` | GET：周、月、年记录日历。 |
| `/dashboard/people` | GET：按人物分组查看已关联人物的记录。 |
| `/insights` | GET：跳转到看板的数据概览。 |
| `/insights/share`、`/insights/highest` | GET：幸福感分布 / 特别的时刻完整页面。 |
| `/insights/words` | GET：幸福词云；`?word=温暖` 回看出现该感受的原文与时刻。 |
| `/leaderboard` | GET：分页查看按人物统计。 |
| `/recent` | GET：分页查看最近的时刻。 |
| `/network` | GET：探索人物与事件的关系。支持 `?event=编号` 或 `?person=编号`。 |
| `/entries/<entry_id>` | GET：阅读日记和关于每个人的感受。 |
| `/people/<person_id>` | GET：个人记录页。 |
| `/entries/new` | GET / POST：打开表单 / 新建记录。 |
| `/entries/<entry_id>/edit` | GET / POST：打开表单 / 保存修改。 |
| `/entries/<entry_id>/delete` | GET / POST：确认页面 / 删除记录。 |
| `/backup` | GET：下载 SQLite 数据库备份。 |
| `/export.json`、`/export.csv` | GET：下载对应格式的数据。 |

`create_app(test_config=None)` 是应用工厂：导入 `app.py` 不会启动服务器，调用工厂可创建独立应用并指定数据库，执行 `main()` 才会监听本机端口。`tests/test_app.py` 使用临时目录、独立数据库和 Flask 的测试客户端验证行为；新增功能时沿用这种方式，不要让测试指向个人数据库。表单 POST 需要有效的 `csrf_token`，测试文件中已有获取令牌的辅助方法。

例如，在自己的测试中可创建一个独立实例：

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from app import create_app

with TemporaryDirectory() as directory:
    app = create_app({
        "TESTING": True,
        "DATABASE": str(Path(directory) / "test.sqlite3"),
        "SECRET_KEY": "test-only-key",
    })
    assert app.test_client().get("/").status_code == 200
```

**数据库迁移**使用 `SCHEMA_VERSION` 和 `PRAGMA user_version` 识别版本。当前版本为 5。修改结构时，应先在备份副本上验证迁移步骤，核对记录数量、原文字段和人物关联。

改变姓名去重规则时，还需重新计算已有的 `persons.name_key` 并处理重名冲突。

运行中的程序不会自动重载源码。修改后停止并重新启动，再运行测试确认行为。升级 `requirements.txt` 中的依赖后，在虚拟环境里重新执行 `python -m pip install -r requirements.txt`。启动脚本会检查 Flask 和 ReportLab 是否可导入。

## 常见问题

- **提示找不到 Python：**安装 Python 3.10 或更新版本；Windows 安装后重新打开终端，必要时重新安装并勾选 PATH 选项。
- **首次安装失败：**检查网络连接后再次运行启动脚本。若已有环境但依赖不完整，使用该环境的 Python 执行 `-m pip install -r requirements.txt`。
- **快捷方式无法启动或移动后失效：**在当前程序文件夹中双击 `run.bat`，重新生成快捷方式；如系统限制了快捷方式生成，仍可直接使用 `run.bat`。
- **旧版数据升级提示存在零或负数：**程序不会自动改写这些数值。先用旧版程序修正相关记录，再使用新版启动；保留原数据库备份。
- **端口已占用或被 Windows 保留：**默认启动会从 5000 起向后查找 100 个端口；如果都不可用，再由操作系统分配可用端口，并打印实际访问地址。指定 `--port` 时会使用该端口；如果该端口不可用，请换一个，例如 `python app.py --port 5100`。
- **浏览器显示拒绝连接：**确认启动窗口仍在运行且没有报错，核对地址和端口。若程序已停止，重新启动。
- **页面没有原来的数据：**检查是否打开了另一份程序，以及 `KINDNESS_DATA_DIR` 是否指向原来的数据目录。
- **日期不正确：**检查电脑的日期和时区设置。打开新建表单时，日期默认取电脑本地的当天。


### 修改页面模板

`templates/*.html` 使用 Jinja 语法，请保留 `{% for %}` / `{% endfor %}` 等成对标签。项目的 `.prettierignore` 已排除这些模板，避免普通 HTML 格式化器破坏条件表达式；需要自动格式化时请使用支持 Jinja 的工具。保存后按 Ctrl+C 停止服务，再启动并刷新页面。
