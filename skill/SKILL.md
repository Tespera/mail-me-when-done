---
name: email-report
description: 任务结束时给用户发送 HTML 邮件报告。用户布置任务时说过"做完邮件通知我 / 完成后发邮件 / 邮件汇报 / email me when done"之类的话，就必须在任务结束时用本技能把报告邮件真的发出去，无论任务成功还是失败；用户临时说"发邮件汇报下进度/结果"也用本技能。不用于：配置邮件服务器、排查 Postfix、发送与任务汇报无关的邮件。
---

# email-report — 任务完成邮件汇报

给用户发任务报告邮件。用户通常在离开电脑后才读到它、无法当场追问，所以内容必须真实、成败说清、手机上好读。

## 流程

1. 用户约定了"做完邮件通知我"后，**立刻记下任务开始时间**（页脚的耗时靠它，事后补不出来）：

   ```bash
   date +%s   # 记住这个数字，发信时原样传给 --started
   ```

   任务过程中把值得展示的截图/图表存到一个固定目录（如工作目录下 `report-assets/`），写报告时引用。
2. 任务结束时（完成、部分完成、失败、被阻塞都算"结束"）：把报告写成 Markdown 文件，然后发送：

   ```bash
   python3 <本技能目录>/scripts/send_report.py report.md \
     -s "任务完成：<一句话主题>" --status success --agent "<你的产品名>" \
     --started <开始时的 epoch 秒>
   ```

   `<本技能目录>` 即本 SKILL.md 所在目录（Claude Code 通常为 `~/.claude/skills/email-report`，
   Codex 为 `~/.codex/skills/email-report`）。
   `--agent` 填你自己的产品名（如 `Claude Code`、`Codex`）——邮件的发件人显示名、
   刊头图、页脚署名会随之切换，别替其他工具署名。

   `--status` 按实际情况选 `success` / `partial` / `failed` / `info`（进度汇报用 info），主题前缀与状态保持一致（任务完成/部分完成/任务失败/进度汇报）。

   任务产出了文件（构建产物、日志、生成的文档等），用 `--attach` 随信带上，可重复指定：

   ```bash
   python3 <本技能目录>/scripts/send_report.py report.md \
     -s "任务完成：<一句话主题>" --status success \
     --attach dist/app.zip --attach build.log
   ```
3. 验证：脚本 exit 0 只代表已提交给本机 Postfix。等 5 秒后运行 `mailq`——队列为空即已交给上游邮件服务器；有滞留条目就把队列内容如实报告在对话里，不要声称"已送达"。
4. 在对话的最终回复里说明邮件已发送及 mailq 验证结果。

## 报告结构

按需取舍（短任务可只留前三节），顺序保持：

```markdown
# <任务名，一句话>

**TL;DR**：一两句话说清干成了什么、有没有坑。

## 完成情况
- 按用户原始要求逐条对照：做了什么、结果如何，有数字给数字

## 关键结果
截图、图表、核心数据表格。图片用本地路径引用：
![验收截图](/path/to/report-assets/final.png)

## 遇到的问题与处理
- 卡过哪里、怎么解决的；没解决的标注"未解决"

## 未完成 / 建议下一步
- 留给用户决策的事项，一条一行
```

## 规则

- 只写有本会话真实工具返回背书的事实；未验证的写"未验证"，推断标注"（推断）"。
- 失败也要发（`--status failed`）：写清卡在哪、试过什么、现场状态。
- 图片必须用本地文件路径（绝对路径或相对 md 文件的路径），脚本会自动内嵌；http 外链图片常被邮箱拦截，不要依赖。
- 报告语言跟随用户的对话语言；代码、命令、路径保持原文。

## 脚本参考

`scripts/send_report.py`（依赖 `markdown` 库，install.sh 已安装）：

- 位置参数：Markdown 文件路径（`-` 表示 stdin）；`-s` 邮件主题（必填）
- `--to`：默认读 `~/.config/email-report/config` 的 `TO`
- `--status success|partial|failed|info`：邮件顶部对应颜色的状态点
- `--attach FILE`：随信发送附件，可重复指定。带附件时脚本会自动把邮件里的图片
  改为 data URI 内联（部分邮箱在带附件的邮件里不解析 cid，图片会掉出正文变成附件）
- `--started TIME`：任务开始时间（`date +%s` 的 epoch 秒，或 ISO8601），页脚显示
  "耗时 2 小时 13 分"。没传就不显示耗时——**不要凭感觉估一个填进去**
- `--duration TEXT`：已有可靠耗时读数（如日志里的总用时）时直接给文本，优先于 `--started`
- 支持表格、代码块、引用块、内嵌图片
- 页脚时间与邮件 Date 头走 `~/.config/email-report/config` 的 `TIMEZONE`（如 `Asia/Shanghai`），
  留空才跟随系统本地时区。别靠 `TZ` 环境变量：AI 工具常被启动命令带偏时区
- 用户自定义模板/样式：`~/.config/email-report/template.html`（整体框架）与 `styles.json`（按标签覆盖样式），存在即生效，缺省用技能自带 `assets/template.html` 与内置样式

## 排查

发送失败先 `mailq` 看滞留原因；`535` 为授权码失效，需用户重新生成并重跑 install.sh（或更新 `/etc/postfix/sasl_passwd` 后执行 `sudo postmap /etc/postfix/sasl_passwd`）。
