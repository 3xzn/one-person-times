# 配置与数据流

## 从一条订阅开始

在 app/sources.local.toml 写入一份完整清单。下面的条目只取五篇候选论文，回看四天。满 7 分上版，8 分开始写全文。

~~~toml
[[sources]]
name = "arXiv · NLP"
type = "arxiv"
query = "cat:cs.CL"
domain = "LLM"
track = "thought"
lookback_hours = 96
max_items = 5
min_board = 7
min_write = 8
~~~

name 作为来源标识，应保持唯一。track 可选 event、thought、tool。主版还有全局最低分 score_threshold。编辑守则与程序内的判分提示共同生效，扩展领域时也要检查 judge.py 和 write.py。

| type | 额外字段 | 注意事项 |
| --- | --- | --- |
| rss、html_list、steam_new | url | 栏目适配器依赖日期链接格式，Steam 适配器筛选独立游戏 |
| arxiv | query | 使用 arXiv 查询语法 |
| github_search | query，可选 min_stars、require_keyword | 名称以 GitHub 开头进入副刊 |
| npm_search | text | 名称以 npm 开头进入副刊 |
| bilibili、bilibili_dynamic | uid | 名称以 B站 开头进入 UP 区，须自行提供有权使用的凭据 |
| local_inbox | 无 | 读取 runtime/inbox 下的 JSON 文件，处理后移入 done，试抓同样会移动文件 |

本地投递格式示例

~~~json
{"source":"示例期刊","items":[{"title":"样稿","url":"https://example.org/item","raw_text":"摘要"}]}
~~~

## 模型与费用

- 启动前从环境注入 DEEPSEEK_API_KEY。可用 DEEPSEEK_BASE_URL 和 DEEPSEEK_MODEL 覆盖配置。接口需要兼容当前请求体中的 chat/completions、JSON 输出和推理参数。使用可信服务地址。
- config.toml 中的价格、峰谷时段、汇率和模型名仅作示例。日预算依据本地统计，可能因重试、单轮超额或计价差异偏离账单。请同时在服务商处设置额度。
- 在根目录用 `python tools/token_audit.py runtime/gazette.db` 查看已有调用的汇总。工具只读数据库，有调用记录时才会生成报告。

## 选装功能

视频投稿需要 BILI_APP_KEY 和 BILI_APP_SECRET，动态需要 BILI_COOKIE。只在获得授权时配置。视频处理可使用字幕，语音识别还需要 FFmpeg、`python -m pip install -r requirements-video.txt` 以及自行准备的 Paraformer 模型目录。把 asr_model_dir 设为包含 model.int8.onnx 与 tokens.txt 的绝对路径。画面描述需要模型支持图像输入。

可选文风检查接口在 write.py 的 _detect_tone。仓库不包含 lieflat、它的样本或模型权重。没有检查脚本时自动跳过该步骤。

## 数据去向

sources.py 抓取，extract.py 提取正文，pipeline.py 调度，judge.py 判重、打分并生成导语，write.py 撰稿，render.py 输出静态页面。默认数据库为 runtime/gazette.db。24 小时是展示窗口，历史记录仍可能保留在数据库、日志或投递目录。备份时使用 SQLite 备份接口，避免只复制运行中的 db 主文件。
