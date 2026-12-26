# 贡献指南

请从小范围修改开始。提交时说明复现步骤、预期结果和验证命令。新信源适配器请提供离线模拟响应，测试单个源失败时其他源仍能完成。改动版面时用虚构数据检查桌面和窄屏显示。

~~~sh
python -m unittest discover -s tests
python tools/demo.py
git diff --check
~~~

不要提交个人配置、真实抓取正文、截图中的个人资料、凭据或第三方模型。涉及费用的测试使用模拟接口。安全问题请参阅 [SECURITY.md](SECURITY.md)。
