# Telegram告警机器人

一个用于接收阿里云机器人 webhook、保存消息、转发到 Telegram、并提供后台管理界面的轻量项目。

## 功能说明

- 接收阿里云机器人 webhook 消息
- 自动保存消息到本地数据库
- 支持按机器人短链接把不同 webhook 分发到不同 Telegram 机器人
- 支持一个 Bot Token 绑定多个群组 ID
- 提供后台管理界面
- 支持手动发送消息到已配置的 Telegram 机器人
- 支持查看消息转发成功/失败状态
- 支持失败日志弹窗查看与重新发送

## 后台默认账号

- 用户名：`admin`
- 密码：`admin888`

## 项目结构

```text
telegram-alert-bot/
  app/
  deploy/
    install.sh
  static/
  templates/
  .config/
    runtime.env.example
  .env.example
  Dockerfile
  requirements.txt
```

## 一键安装

适用于 Ubuntu / Debian 服务器，默认安装到 `/opt/telegram-alert-bot`，默认端口 `8002`。

先把下面这条命令里的 GitHub 用户名替换成你自己的仓库地址：

```bash
curl -fsSL https://raw.githubusercontent.com/trowar/telegram-alert-bot/main/deploy/install.sh | REPO_URL=https://github.com/trowar/telegram-alert-bot.git bash
```

安装脚本会自动完成这些事情：

- 安装 `git`、`python3`、`python3-venv`
- 克隆或更新仓库
- 创建 `.env`
- 创建 `.config/runtime.env`
- 自动生成 `SESSION_SECRET`
- 创建 Python 虚拟环境
- 安装依赖
- 写入 `systemd` 服务
- 启动服务

安装完成后常用命令：

```bash
systemctl status telegram-alert-bot
systemctl restart telegram-alert-bot
journalctl -u telegram-alert-bot -f
```

## 手动部署

```bash
git clone https://github.com/trowar/telegram-alert-bot.git
cd telegram-alert-bot
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
mkdir -p .config
cp .config/runtime.env.example .config/runtime.env
uvicorn app.main:app --host 0.0.0.0 --port 8002
```

## 配置文件

### `.env`

```env
ALERT_TOKEN=
DEBUG_TOKEN=
SESSION_SECRET=
CAPTURE_DIR=captures
APP_DATA_DIR=data
```

字段说明：

- `ALERT_TOKEN`：可选，阿里云 webhook 访问令牌
- `DEBUG_TOKEN`：可选，调试接口访问令牌
- `SESSION_SECRET`：后台登录会话签名密钥
- `CAPTURE_DIR`：保存 webhook 原始消息的目录
- `APP_DATA_DIR`：SQLite 数据库存放目录

### `.config/runtime.env`

```env
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
```

字段说明：

- `TELEGRAM_BOT_TOKEN`：默认 Telegram Bot Token
- `TELEGRAM_CHAT_ID`：默认 Telegram 群组或频道 ID

这两个值也可以在后台的“Telegram机器人配置”页面里修改。

## 运行地址

默认启动后可访问：

- 登录页：`http://<server-ip>:8002/login`
- 消息列表：`http://<server-ip>:8002/messages`
- 健康检查：`http://<server-ip>:8002/healthz`

## 阿里云 webhook 配置

后台支持为每个机器人生成独立短链接。

阿里云里建议这样配置：

- 机器人平台：`自定义`
- 数据格式：`格式A`
- webhook 地址：填写后台生成的短链接

## Docker 运行

```bash
docker build -t telegram-alert-bot .
docker run --rm -p 8002:8000 --env-file .env telegram-alert-bot
```

## API 路由

- `GET /login`
- `POST /login`
- `POST /logout`
- `GET /messages`
- `POST /messages/manual-send`
- `POST /messages/{message_id}/retry`
- `GET /settings`
- `POST /settings/robots`
- `POST /settings/robots/{robot_id}`
- `POST /settings/robots/{robot_id}/delete`
- `GET /profile`
- `POST /profile/password`
- `GET /guide/aliyun-robot-config`
- `GET /healthz`
- `GET|POST|PUT|PATCH|DELETE|OPTIONS /webhook/aliyun`
- `GET|POST|PUT|PATCH|DELETE|OPTIONS /w/{webhook_slug}`
- `GET /debug/captures`
- `GET /debug/captures/{capture_id}`

## 推送到 Git

如果你本地已经初始化了 Git，但还没有远程仓库，可以这样推送：

```bash
git remote add origin https://github.com/trowar/telegram-alert-bot.git
git branch -M main
git add .
git commit -m "feat: init telegram alert bot"
git push -u origin main
```
