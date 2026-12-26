<p align="center">
  <a href="README.md"><strong>简体中文</strong></a>　 · 　<a href="README.en.md">English</a>
</p>

![一人时报 · One Person Times](docs/masthead.svg)

# 一人时报 · 如果一份报纸只有你一个读者

**你挑信源，定选稿的尺度。AI 负责读稿、归并和撰写。版面昼夜更新，每条消息有自己的 24 小时。**

[![v0.8.0](https://img.shields.io/badge/version-0.8.0-a8322a)](CHANGELOG.md)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-33332e)](requirements.txt)
[![SQLite](https://img.shields.io/badge/storage-SQLite-665744)](app/gazette/db.py)
[![MITNC-1.1](https://img.shields.io/badge/license-MITNC--1.1-a8322a)](LICENSE)

[读一份样报](#读一份样报) · [怎么选稿](#怎么选稿) · [离线试读](#离线试读) · [编自己的报](#编自己的报) · [让它持续更新](#让它持续更新) · [许可](#许可)

## 读一份样报

早上，你想知道昨天那篇论文用了什么新办法。午休时，你关心的独立游戏工作室发了开发日志。晚上回来，又有几家媒体报道了同一次模型发布。

在《一人时报》里，你可以只订一个研究方向、一个作者或一个频道。**同一件事的几篇报道可以合成一条，来源链接留在一起。** 想扫一眼就读导语，想追下去就展开全文，点标题还能回到原文。

[![演示版面，依次展示离线转写、末班车与就业、潮汐地图三则虚构稿件](docs/edition.png)](docs/edition.png)

*用仓库里的演示脚本生成。稿件均为虚构，点击图片可放大。*

比如，样报里那篇谈末班车的研究，原文可能早在上周就发表了。假设它今天 **17:40** 才被抓到并登上版面，到了午夜，它仍然在。明天 **17:40** 满一天后，下一次排版就会把这条稿件移出。要让较早的文章也有机会入选，可以单独调长这个来源的抓取回看时间。

**先看刚上版的，还是先看最重要的？** 默认按上版时间倒序，同一轮里高分在前。你也可以直接按分数排序，或按来源、分数、稿件类型筛选，再搜标题和导语。

## 怎么选稿

一款游戏定了发售日，一篇论文提出新解释，一个工具省掉了原先半天的工作。这三条消息，值得读的理由各不相同。给来源选定类型后，模型按[编辑守则](app/prompts/editor.md)里相应的标准判断。

| 稿件类型 | 编辑要回答的问题 | 适合的材料 |
| --- | --- | --- |
| 事件 · `event` | 发生了什么，影响到谁？ | 发布、政策、版本更新 |
| 观点 · `thought` | 作者提出了什么解释，证据能支持到哪一步？ | 论文、评论、视频 |
| 工具 · `tool` | 它让哪件事变得可行，使用条件是什么？ | 软件、插件、开发工具 |

默认 **6 分上版，7 分起可写全文**。来源可以设更高的门槛，写稿还受轮次和预算限制。GitHub 和 npm 的工具动态单列在**插件副刊**。**UP 区**保留近期视频和动态的分数与理由，落选的也能看，方便你回头调整选稿标准。

## 离线试读

下载源码后，在仓库根目录打开终端。需要 **Python 3.11 或更新版本**。选用对应系统的命令即可。

<details open>
<summary><strong>Windows · PowerShell</strong></summary>

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python tools/demo.py
~~~

</details>

<details>
<summary><strong>macOS / Linux</strong></summary>

~~~sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/demo.py
~~~

</details>

打开终端打印的地址，或双击 `runtime/demo/index.html`。安装依赖后，演示可离线运行。它只用内存数据库，无需模型密钥，也不会改动你的正式版面。

## 编自己的报

### 1. 选信源

在仓库根目录运行以下命令，浏览器会打开本机的源管理页。

~~~sh
python tools/sources_admin.py
~~~

可以先用示例里的 arXiv 和 Python Blog。保存后，个人订阅写入 `app/sources.local.toml`。按 Ctrl+C 关闭管理页，继续在同一终端操作。

### 2. 写下什么值得读

如果你在做游戏，试着把下面这段加进个人编辑守则，观察下一轮的选稿。

> 我关心小团队怎么做设计取舍。开发日志里，如果作者写出了放弃哪个方案、为什么放弃，以及试玩后改了什么，请优先选入。只有宣传片和发售倒计时的稿件可以略过。

复制要调整的示例，在同一目录按下表命名。每个个人文件会**完整替代**对应示例，Git 默认忽略这些个人文件。

| 要改什么 | 仓库示例 | 个人文件名 |
| --- | --- | --- |
| 订阅、类型、回看时长 | [sources.toml](app/sources.toml) | `sources.local.toml` |
| 选题和打分标准 | [editor.md](app/prompts/editor.md) | `editor.local.md` |
| 报头、时区、门槛、模型和费用 | [config.toml](app/config.toml) | `config.local.toml` |

### 3. 试抓，再出报

进入 `app` 目录。下面两条 Python 命令会初始化数据库并试抓来源，无需模型密钥。试抓会联网，启用本地投递时也会移动收件文件。

~~~sh
cd app
python -m gazette init
python -m gazette test-sources
~~~

准备好出报时，在当前进程环境设置 `DEEPSEEK_API_KEY`。程序不会自动载入 `.env`。先核对[模型、价格和额度](docs/configuration.md)，再运行下面的命令。

> **费用与隐私**　完整轮次会向模型服务发送材料和编辑要求，可能产生费用。请对照原文核实稿件。只想试抓并保存材料时，可用 `python -m gazette round --skip-llm`，未判分的材料暂不上版。

~~~sh
python -m gazette round
python -m gazette status
~~~

打开仓库根目录下的 **`runtime/site/index.html`**。如果没有新稿，先到「源健康」看抓取结果，再查「成本」里的调用记录和预算。

## 让它持续更新

一次 `round` 完成一轮采编。浏览器刷新只会重读静态页面。按[部署指南](deploy/README.md)启用随附的 systemd 计时器，就能每 10 分钟运行一轮。24 小时是主版的展示窗口，数据库仍可能保留历史记录。

| 接下来想做什么 | 入口 |
| --- | --- |
| 加入新来源、调预算、配置视频处理 | [配置与数据流](docs/configuration.md) |
| 只用已有数据重新排版 | 在 `app/` 执行 `python -m gazette render` |
| 检查模型用量 | 在根目录执行 `python tools/token_audit.py runtime/gazette.db` |
| 查看实现或提交修改 | [核心代码](app/gazette/) · [贡献指南](CONTRIBUTING.md) · [测试流程](.github/workflows/test.yml) |
| 配置访问权限或报告安全问题 | [安全与隐私](SECURITY.md) |

## 许可

《一人时报》采用 **[MIT + No Capture 1.1（MITNC-1.1）](LICENSE)**，属于源码可用许可，不符合 OSI 的开源定义。未被排除的使用者可按条款使用、修改、分发和商用。再分发时须保留版权声明、完整许可文本和相关标识。排除条件与适用范围以 [LICENSE](LICENSE) 为准。

第三方依赖、外部服务、模型和订阅材料各自适用原有条款。
