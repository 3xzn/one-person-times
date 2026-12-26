# 一人时报 · One Person Times

**为你选编，24 小时滚动。** [English](README.en.md)

如果一份报纸只有你一个读者，你会让哪些消息登上头版？

你挑信源，写下自己关心的问题。每一轮，程序抓取新材料，把报道同一件事的链接放在一起，按事件、观点、工具分别打分。够分的消息登上版面，重要的稿件可以展开读全文。每条消息从上版时算起，满 24 小时自然移出。今天才收到的上周论文，也有完整的一天。

| 版面 | 读什么 |
| --- | --- |
| 主版 | 按上版时间倒序，同一轮按得分排序，可筛选和搜索 |
| 插件副刊 | 单列 GitHub 与 npm 的工具动态 |
| UP 区 | 看视频和动态被选中或落选的理由 |
| 源健康、成本 | 哪些源没抓到，哪一步用了多少 token |

## 先看一份样报

使用 Python 3.11 或更新版本。在项目根目录创建虚拟环境。

~~~sh
python -m venv .venv
~~~

Windows PowerShell 运行 `.\.venv\Scripts\Activate.ps1`，macOS 或 Linux 运行 `source .venv/bin/activate`。激活后执行以下命令。

~~~sh
python -m pip install -r requirements.txt
python tools/demo.py
~~~

打开终端打印的地址，或直接打开 `runtime/demo/index.html`。示例是虚构稿件。演示使用内存数据库，无需密钥，安装依赖后可以离线运行。

## 编自己的报

在根目录运行 `python tools/sources_admin.py`，浏览器会打开本机的源管理页。初次保存会创建个人订阅文件。也可以手动复制下表中的示例。个人文件整份替代同名示例，Git 默认忽略它们。

| 示例 | 个人文件 | 可调整内容 |
| --- | --- | --- |
| `app/sources.toml` | `app/sources.local.toml` | 订阅、分类、抓取量 |
| `app/config.toml` | `app/config.local.toml` | 报头、时区、上版与写稿门槛、费用估算 |
| `app/prompts/editor.md` | `app/prompts/editor.local.md` | 关注和排除什么，什么值得高分 |

进入 `app` 目录，先初始化，再试抓。试抓会访问订阅网站，无需模型密钥。

~~~sh
cd app
python -m gazette init
python -m gazette test-sources
~~~

需要自动判分和撰稿时，在当前进程环境设置 `DEEPSEEK_API_KEY`。请先核对所用模型和计费参数，详见 [配置说明](docs/configuration.md)。程序不会自动读取 .env。下面的 round 会向模型服务发送材料并可能产生费用。

~~~sh
python -m gazette round
python -m gazette status
~~~

打开 `runtime/site/index.html`（相对仓库根目录）。若只想重排已有稿件，运行 `python -m gazette render`。抓取而不调用模型可用 `python -m gazette round --skip-llm`，未判分的材料不会登上版面。

## 长期运行

每次 round 执行一轮并退出。浏览器刷新只重读静态页面。要每十分钟更新，请参考 [Linux 部署](deploy/README.md)。建议先在本机使用，版面会显示订阅、判分理由和费用。模型稿件可能出错，请沿标题链接查看原文。

## 开发与测试

核心代码在 `app/gazette/`。从根目录运行 `python -m unittest discover -s tests`，无需真实账号。[贡献指南](CONTRIBUTING.md) · [安全与隐私](SECURITY.md)

## 发布状态

当前为发布候选版，项目许可证待确认。外部模型、订阅内容和可选工具各自适用其原有条款。
