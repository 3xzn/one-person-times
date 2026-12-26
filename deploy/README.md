# Linux 单机部署

下例面向已有 Python 3.11+、venv 和 systemd 的主机。使用全新的 /srv/gazette 目录，代码由管理员维护。已有同名服务时先核对路径，避免覆盖。先在本地完成离线演示。

## 安装

把仓库复制到 /srv/gazette，确保服务账号可读代码。以下命令由管理员执行。

~~~sh
cd /srv/gazette
id gazette >/dev/null 2>&1 || useradd --system --home /srv/gazette --shell /usr/sbin/nologin gazette
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
install -d -o gazette -g gazette -m 0750 runtime
install -d -m 0700 /etc/gazette
test -e /etc/gazette/env || install -m 0600 .env.example /etc/gazette/env
sudo -u gazette sh -c 'cd /srv/gazette/app && ../venv/bin/python -m gazette round --no-fetch --skip-llm'
~~~

在 /etc/gazette/env 填写自己的环境变量，每行 KEY=value。不要把凭据写入服务文件。把自用配置放在 app 下的 .local 文件中。服务仅能写 runtime 和独立的临时目录。

## 开启轮询

以下步骤将启动联网抓取和可能计费的模型调用。先核对额度与来源。

~~~sh
install -m 0644 deploy/gazette-round.service deploy/gazette-round.timer /etc/systemd/system/
systemctl daemon-reload
systemctl start gazette-round.service
journalctl -u gazette-round.service -n 20 --no-pager
systemctl enable --now gazette-round.timer
systemctl list-timers gazette-round.timer
~~~

手动确认首轮结果后再开启计时器。停用后续调度用 `systemctl disable --now gazette-round.timer`。正在执行的轮次会继续运行。

## 浏览

最简单的方式是以 gazette 用户运行下面的命令，经 SSH 端口转发在本机查看。

~~~sh
sudo -u gazette /srv/gazette/venv/bin/python -m http.server 8080 --bind 127.0.0.1 --directory /srv/gazette/runtime/site
~~~

长期运行可改用 nginx-gazette.conf 模板。仅允许 Web 服务账号穿过 runtime 并读取 site 目录，可用目录 ACL 单独授权。不要把数据库、日志或配置目录设为站点根。用 nginx -t 验证后再重载。对外访问前自行配置认证和 HTTPS。
