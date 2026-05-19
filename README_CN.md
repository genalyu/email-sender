# 群发邮件工具

多账号群发邮件，单个账号达到每日上限后自动切换，支持 CID 图片内嵌、全局去重、断点续传。

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 编辑 config.yaml，配置发送账号和收件人范围

# 3. 试运行（不会真正发送）
python sender.py config.yaml --dry-run --max 10

# 4. 正式发送（先限制10封测试）
python sender.py config.yaml --max 10

# 5. 全量发送
python sender.py config.yaml
```

## 从种子学号生成邮箱列表

如果你通过 `get_email.py` 扫描或其他方式收集到了一些零散的学号，可以用 `generate_emails.py` 自动扩展、合并号段、去重，生成完整的邮箱列表：

```bash
# 从种子学号扩展（每个学号前后 ±50）
python generate_emails.py --seeds seeds.csv --expand 50 --domain stu.ecnu.edu.cn

# 只预览统计，不生成文件
python generate_emails.py --seeds seeds.csv --expand 50 --domain stu.ecnu.edu.cn --dry-run

# 查看已发送了多少邮箱
python generate_emails.py --list-sent

# 清除已发送记录（重新发送）
python generate_emails.py --reset-sent
```

种子 CSV 格式（必须包含 id 列）：
```csv
id
10245102432
10245102500
```

生成后在 `config.yaml` 中切换为 CSV 模式：
```yaml
target:
  mode: csv
  csv_file: "emails_generated.csv"
```

## 配置说明

打开 [config.yaml](config.yaml)，修改以下配置：

### 1. 收件人范围

#### 模式一：数字遍历（Pattern Mode）

使用 `pattern` 模板，`{id}` 会被 `start` 到 `end` 的数字逐个替换：

```yaml
target:
  mode: range
  range:
    pattern: "{id}@stu.ecnu.edu.cn"
    start: 10000000000
    end: 10999999999
    step: 1
```

| pattern | start | end | 生成结果 |
|---|---|---|---|
| `{id}@stu.ecnu.edu.cn` | 10000000000 | 10999999999 | 10000000000@stu.ecnu.edu.cn, ... |
| `s{id}@example.com` | 1001 | 2000 | s1001@example.com, ... |

#### 模式二：CSV 文件导入

```yaml
target:
  mode: csv
  csv_file: "emails.csv"
```

### 2. 发送方账号

```yaml
senders:
  - name: "发件账号1"
    smtp_host: "smtp.example.com"
    smtp_port: 587
    use_tls: true                   # true=TLS(587端口), false=SSL(465端口)
    email: "sender1@example.com"
    password: "your_password"
    display_name: "市场部"
    daily_limit: 500                # 每日上限，达到后自动切换
```

#### 163 邮箱示例

```yaml
senders:
  - name: "163 Sender"
    smtp_host: "smtp.163.com"
    smtp_port: 465
    use_tls: false
    email: "13626375818@163.com"
    password: "你的授权码"           # 不是登录密码！在 163 邮箱设置中获取
    display_name: "平台推荐"
    daily_limit: 50
```

### 3. 邮件内容 + 内嵌图片

```yaml
email:
  subject: "两个实用平台推荐"
  template: "templates/email.html"
  text_template: "templates/email.txt"
  images:
    - path: "templates/logo.png"
      cid: "logo"                   # 在 HTML 中用 src="cid:logo" 引用
    - path: "templates/banner.jpg"
      cid: "banner"                 # 图片作为 CID 附件嵌入邮件，收件人离线也能看到
```

在 `templates/email.html` 中引用：
```html
<img src="cid:logo" alt="Logo" style="max-width: 100%;">
```

### 4. 发送参数

```yaml
sending:
  delay_seconds: 3          # 每封邮件间隔（秒），避免被判定为垃圾邮件
  max_retries: 2            # 发送失败重试次数
  retry_delay_seconds: 10   # 重试间隔
  resume: true              # 断点续传
  batch_size: 50            # 每 N 封保存进度
```

## 命令行选项

```
python sender.py [配置文件] [选项]

选项：
  --dry-run      试运行，只显示不发送
  --max N        最多发送 N 封（0 = 不限制）
  --no-resume    忽略上次进度，从头开始
```

## 邮箱收集工具 (get_email.py)

扫描各高校网站公开页面（奖学金公示、录取名单等），自动抓取学号、邮箱和手机号：

```bash
pip install httpx pandas pdfplumber playwright lxml ttkbootstrap beautifulsoup4 html5lib
python -m playwright install chromium
python get_email.py
```

会弹出 GUI 窗口：
- **目标**：输入域名（如 `ecnu.edu.cn`）
- **搜索页数**：每个关键词搜几页
- **收集联系方式**：勾选后才提取手机号/邮箱
- **开始扫描**：结果保存到 `~/Desktop/sfz_scan/sensitive_files/`

Mac 上会自动使用 Playwright 内置 Chromium，无需安装 Edge。

## 去重与断点续传

| 文件 | 作用 |
|---|---|
| `logs/state.json` | 记录当前 CSV 索引和每日发送计数。每天重置计数，保留索引。 |
| `logs/sent_emails.txt` | **持久化已发送邮箱列表**。每次发送后追加，重启/跨天自动跳过已发邮件，保证绝不重复。 |
| `generate_emails.py` | 合并零散学号的号段，去重后生成邮箱列表。 |

## 常见问题

**问：怎么知道哪些邮箱发送失败了？**

答：查看 `logs/sender.log` 日志文件，以及 `logs/state.json` 中的 `failed_emails` 字段。

**问：第二天发送计数会重置吗？**

答：会。每天自动重置各账号的发送计数，但 `sent_emails.txt` 跨天持久化，已发的邮箱不会重发。

**问：所有账号都达到上限了怎么办？**

答：程序会停止运行并输出报告。第二天计数重置后可重新运行。

**问：Gmail 发不出去？**

答：Gmail 需要开启"应用专用密码"，在 Google 账号设置中生成，填入 `password` 字段。

**问：163 邮箱授权码怎么获取？**

答：登录 163 网页版 → 设置 → POP3/SMTP/IMAP → 开启 SMTP 服务 → 按提示获取授权码。

## 项目结构

```
email-sender/
├── config.yaml              # 主配置文件
├── sender.py                # 主发送程序
├── generate_emails.py       # 种子学号扩展 → 邮箱列表（自动去重）
├── get_email.py             # 网站扫描工具（GUI），抓取学号/邮箱
── collect_emails.py        # 剪贴板邮箱收集器
├── export_wecom_emails.js   # 企业微信网页版导出脚本
├── requirements.txt         # Python 依赖
── templates/
│   ├── email.html           # HTML 邮件模板
│   └── email.txt            # 纯文本备用
└── logs/
    ├── sender.log           # 发送日志
    ├── state.json           # 每日进度状态（自动生成）
    └── sent_emails.txt      # 持久化已发送邮件记录（绝不重发）
```
