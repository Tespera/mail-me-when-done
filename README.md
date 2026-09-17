# mail-me-when-done

> 把 Mac 里沉睡的邮局（自带 Postfix），改造成 Claude Code 的深夜工作汇报系统。
>
> Turn the dormant post office inside your Mac (built-in Postfix) into Claude Code's overnight
> work-report system. Say "email me when done" — get a clean, mobile-friendly HTML report.
> [English section below ↓](#english)

下班前丢给 Claude Code 一个长任务，加一句 **"做完邮件通知我"** ——任务结束时（无论成功还是失败），你的邮箱会收到一封排版干净、手机上好读的图文报告：干了什么、结果如何、卡在哪里、截图为证。

![邮件效果](docs/screenshots/demo.png)

## 它是怎么工作的

```
Claude Code 完成任务
   │  写 Markdown 报告（含截图）
   ▼
send_report.py           渲染成内联样式 HTML + 图片内嵌 + 可选附件
   │  /usr/sbin/sendmail
   ▼
macOS 自带 Postfix       按需唤醒，SASL 认证
   │  STARTTLS / SSL
   ▼
你的邮箱服务商 SMTP  ──►  📱 你的收件箱
```

没有第三方服务、没有 API key、没有常驻进程——用的全是 macOS 出厂就带、休眠了十几年的老基建。

## 安装

前提：macOS + 一个 AI 编码工具（[Claude Code](https://claude.com/claude-code) 与 [Codex](https://openai.com/codex) 由安装向导直接支持）+ 一个支持 SMTP 的邮箱。

```bash
git clone https://github.com/tespera/mail-me-when-done.git
cd mail-me-when-done
./install.sh
```

向导会带你走完全程：选服务商 → 填邮箱和授权码 → 自动配置 Postfix → 选择给 Claude Code / Codex（或都装）装技能 → 发测试邮件。收到测试邮件即成功。

### Codex 与其他 AI 工具

- **Claude Code / Codex (ChatGPT)**：`install.sh` 内置支持，装给谁由向导询问。邮件的发件人名、刊头、页脚署名会随实际发信的工具自动切换（谁干的活谁署名）。
- **其他工具（Cursor、Gemini CLI、Copilot、Windsurf…）**：本技能遵循 Agent Skills 开放规范，手动装也简单：
  1. 跑 `install.sh` 时选「都不装」（只配 Postfix 与发送脚本）；
  2. 把仓库里的 `skill/` 目录拷到你工具的 skills 目录（或把 `SKILL.md` 的要点写进它的规则文件，如 `AGENTS.md`）；
  3. 发报告就是一条命令：`python3 <skill目录>/scripts/send_report.py report.md -s "主题" --status success`——任何能执行 shell 命令的 AI 工具都能用。

### 支持的邮箱服务商

| 服务商 | SMTP | 密码类型 |
|---|---|---|
| QQ 邮箱 / Foxmail | smtp.qq.com:587 | 授权码 |
| 网易 163 / 126 | smtp.163.com:465 | 授权密码 |
| Gmail | smtp.gmail.com:587 | 应用专用密码（需两步验证） |
| Outlook / Hotmail | smtp-mail.outlook.com:587 | 应用密码 |
| iCloud | smtp.mail.me.com:587 | App 专用密码 |
| 阿里云邮箱 | smtp.aliyun.com:465 | 邮箱密码 / 授权码 |
| 其他 | 自定义主机 + 端口 | — |

> 各家的"授权码 / 应用密码"都不是登录密码，在邮箱设置里生成，可随时吊销。

## 使用

**跟 Claude Code 说**（推荐）：

```
把 X 项目的测试全跑一遍，失败的修掉，做完邮件通知我
```

任务结束时 Claude 会自动写报告、渲染、发送、验证投递。失败也会发（红色状态点），你等一晚上最怕的是"没有消息"，不是坏消息。

**命令行手动发**：

```bash
# 一行纯文本
echo "备份完成" | mail -s "每日备份" you@example.com

# 富文本报告（Markdown → 内联样式 HTML，本地图片自动内嵌）
python3 ~/.claude/skills/email-report/scripts/send_report.py report.md \
  -s "任务完成：数据迁移" --status success

# 带上任务产出的文件（可重复指定）
python3 ~/.claude/skills/email-report/scripts/send_report.py report.md \
  -s "任务完成：构建发布" --status success \
  --attach dist/app.zip --attach build.log

# 页脚显示耗时：任务开始时 `date +%s` 记一个数，发信时传进来
python3 ~/.claude/skills/email-report/scripts/send_report.py report.md \
  -s "任务完成：全量回归" --status success --started 1758078000
```

`--status` 四档：`success` 绿 / `partial` 橙 / `failed` 红 / `info` 蓝。

`--attach` 随信发送附件。带附件时脚本会自动把邮件里的图片改成 data URI 内联——部分邮箱（QQ 邮箱 / Foxmail）在带附件的邮件里不解析 `cid`，图片会掉出正文变成附件。

`--started` 任务开始时间（`date +%s` 的 epoch 秒，或 ISO8601），页脚多一行"耗时 2 小时 13 分"；已有可靠读数时也可以用 `--duration "约 2 小时"` 直接给文本。不传就不显示，脚本不会替你估。

### 页脚时间的时区

页脚时间和邮件 `Date` 头默认跟随系统本地时区。**AI 工具的启动命令常带着 `TZ` 环境变量**（例如 `TZ="Europe/Oslo" claude`），进程里的"本地时间"就跟着漂，收到的报告时间对不上。想钉死时区，在 `~/.config/email-report/config` 里写：

```
TIMEZONE=Asia/Shanghai      # IANA 时区名，或 +08:00 这类固定偏移
```

页脚会显示成 `2026-09-17 11:05 (UTC+8)`，`Date` 头同步用该偏移。重装不会覆盖这一行。

### 自定义邮件模板

默认模板走克制路线：白底、细分割线、近乎单色。想换风格**不用改代码**，在 `~/.config/email-report/` 下放两个可选文件即可，存在即生效，升级/重装不丢：

- **`template.html`** — 整体框架（页眉字标、页脚签名、布局）。从技能自带的 `skill/assets/template.html` 复制一份来改，注意保留占位符：`{{CONTENT}}` 报告正文、`{{STATUS_LINE}}` 状态行、`{{PREHEADER}}` 预览摘要、`{{HOST}}` 主机名、`{{NOW}}` 发送时间（含 UTC 偏移）、`{{DURATION}}` 耗时（自带前置分隔符与 nowrap，没传耗时时是空串）、`{{FONT_TEXT}}` 字体栈。
- **`styles.json`** — 按元素覆盖字号配色，键是标签名、值是完整内联 CSS，逐键覆盖，例如：

  ```json
  {
    "h1": "margin:0 0 14px;font-size:26px;color:#0b3d91;",
    "a": "color:#e4572e;text-decoration:none;"
  }
  ```

- **`masthead*.png`** — 页眉图（建议 1280×168，即 640×84 的 2x）。按发信工具自动选用：`masthead-claude.png` / `masthead-codex.png` / `masthead.png`（通用兜底），同名文件放配置目录即可逐个覆盖。页眉是随邮件内嵌的图片，不受邮件 CSS 的任何限制，想怎么设计怎么设计——这也是各家精致事务邮件的通用做法。

防缩放排版、样式内联、图片内嵌这些邮件 HTML 的底层处理在脚本里，不会被自定义模板破坏。唯一要守的规矩：别在模板里引入不折行的超宽元素，否则手机客户端会把整封邮件等比缩小。

### 进阶：让 Claude 自动判断要不要发

不想每次都说"做完邮件通知我"？把下面这段加进你的全局 `~/.claude/CLAUDE.md`，Claude 会自己判断：

```markdown
## 长程任务自动邮件汇报

判据不是"任务大小"，而是**我大概率看不到对话里的汇报**：任务连续自主执行超过约 30 分钟、
且期间我没有插过话（接到长任务时用 `date` 记一下开始时间，结束时对比），就视为我已离开电脑——
任务结束时（完成、失败、被阻塞都算"结束"）自动用 email-report 技能发报告邮件。
为什么：我在场时邮件是噪音，我离开时对话里的汇报我看不见。

- 我明确说"做完邮件通知我" → 无论时长一律发；明确说"不用发邮件" → 一律不发。
- 一个任务只发一封总结邮件，不要过程中刷屏；追加的小修小补不重复发。
```

关键设计：不要让 Claude 判断"我在不在线"（它感知不到），判断"任务是否自主跑了很久"（它可以用 `date` 真实测量）。

## 安全说明

- 授权码只写入 `/etc/postfix/sasl_passwd`（root 所有、权限 600），不出现在任何日志或 shell 历史里
- Postfix 保持 `inet_interfaces = loopback-only`（macOS 默认），只监听本机回环，**不对外开放任何端口**——请勿自行改成对外监听，开放中继会在几小时内被扫描器利用
- `install.sh` 每次运行前都会给 `main.cf` 做时间戳备份

## 常见问题

**测试邮件没收到？** 先 `mailq`：队列为空说明已交给服务商（查垃圾箱）；有滞留条目看原因，`535` 是授权码错误，重新生成后重跑 `./install.sh`。

**手机上看字很小？** 本项目模板已处理（防缩放排版）。如果你自己改模板，记住：手机端字小的真凶通常不是字号，而是超宽元素（不折行的代码块、长链接）触发了客户端整页缩放。

**发件人显示成 "Code Claude"？** 中文环境客户端会把两个英文单词当人名做"姓前名后"重排。本项目用不换行空格（U+00A0）连接词间规避；改 `FROM_NAME` 时注意保留。

**macOS 系统更新后失效？** 大版本升级可能重置 `/etc/postfix/main.cf`，重跑 `./install.sh` 即可。

## 卸载

```bash
./uninstall.sh
```

Postfix 恢复为仅本地投递，技能与配置全部移除。

---

## English

**What**: Tell Claude Code *"email me when done"* before leaving work. When the (possibly hours-long) task finishes — success or failure — you get a polished HTML report in your inbox: what was done, key results, blockers, with screenshots embedded.

**How**: macOS ships with a dormant Postfix. `install.sh` configures it as an authenticated relay to your mail provider (QQ/163/Gmail/Outlook/iCloud/Aliyun/custom), installs the skill for Claude Code and/or Codex (your pick), and sends a test email. No third-party service, no API key, no daemon. Other agents (Cursor, Gemini CLI, …) work too — the skill follows the open Agent Skills format, and any agent that can run shell commands can call the sender script directly.

```bash
git clone https://github.com/tespera/mail-me-when-done.git
cd mail-me-when-done && ./install.sh
```

Manual use: `python3 ~/.claude/skills/email-report/scripts/send_report.py report.md -s "Subject" --status success [--attach FILE ...] [--started EPOCH]` renders Markdown to inline-styled HTML (mobile-safe, images embedded) and sends through local Postfix. `--started` adds an elapsed-time line to the footer; set `TIMEZONE=` in `~/.config/email-report/config` to pin the footer/`Date` timezone (agents are often launched with a `TZ` env var that shifts it).

**Security**: credentials live only in root-owned `/etc/postfix/sasl_passwd` (mode 600); Postfix stays loopback-only. Uninstall with `./uninstall.sh`.

## License

MIT
