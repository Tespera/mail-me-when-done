#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
send_report.py — 把 Markdown 报告渲染成排版干净的 HTML 邮件，经本机 Postfix 发送。
mail-me-when-done 项目核心脚本: https://github.com/tespera/mail-me-when-done

用法:
    python3 send_report.py report.md -s "邮件主题"
    python3 send_report.py report.md -s "主题" --status success
    python3 send_report.py report.md -s "主题" --attach build.log --attach dist/app.zip
    python3 send_report.py report.md -s "主题" --started 1758078000   # 页脚显示耗时
    cat report.md | python3 send_report.py - -s "主题"

参数:
    report.md            Markdown 文件路径（'-' 表示从 stdin 读取）
    -s / --subject       邮件主题（必填）
    --to                 收件人（默认读配置文件）
    --status             可选状态标记: success / partial / failed / info
    --agent              发信的 AI 工具名（如 "Claude Code"、"Codex"）。
                         发件人显示名、刊头图、页脚署名三处联动切换；
                         不传时依次回退: 配置 FROM_NAME → CLAUDECODE 环境变量 → "AI"
    --attach             附件路径，可重复指定；带附件时图片改用 data URI 内联（见下）
    --started            任务开始时间: `date +%s` 的 epoch 秒，或 ISO8601
                         （2026-09-17T09:30:00）。页脚据此显示"耗时 X"
    --duration           直接给定耗时文本（如 "约 2 小时"），优先于 --started

配置文件 ~/.config/email-report/config（install.sh 自动生成）:
    TO=you@example.com          # 默认收件人
    FROM=you@example.com        # 发件地址，必须与 SMTP 登录账号一致
    FROM_NAME=Claude Code       # 发件人显示名
    TIMEZONE=Asia/Shanghai      # 页脚时间与 Date 头的时区，留空=跟随系统本地时区

自定义模板（都是可选项，放在 ~/.config/email-report/ 下，存在即生效，升级不丢）:
    template.html   整体框架。占位符: {{CONTENT}} 报告正文 / {{STATUS_LINE}} 状态行 /
                    {{MASTHEAD}} 页眉图(cid) / {{PREHEADER}} 预览摘要 / {{HOST}} 主机名 /
                    {{NOW}} 发送时间(带 UTC 偏移) / {{DURATION}} 耗时(自带前置分隔符与
                    nowrap，未提供 --started/--duration 时为空串) / {{FONT_TEXT}} 字体栈。
                    缺省用技能自带 assets/template.html。
    styles.json     按标签覆盖元素样式，如 {"h1": "font-size:26px;color:#0b3d91;"}，
                    键为 TAG_STYLES 里的标签名，值为完整内联 CSS，逐键覆盖。
    masthead*.png   页眉图（建议 1280x168，即 640x84 的 2x)。按发信工具自动选:
                    masthead-claude.png / masthead-codex.png / masthead.png(通用)，
                    同名文件放 ~/.config/email-report/ 可逐个覆盖。
                    页眉不受邮件 CSS 限制——它是一张随邮件内嵌的图片，可任意设计。
    status-*.png    状态横幅图（status-success / partial / failed / info .png，建议宽 1280），
                    缺省用技能自带资产；资产缺失时自动退回文字戳记。

图片: Markdown 里用本地路径引用（![说明](/绝对路径/xxx.png)），
      会自动内嵌进邮件（cid 附件），收件端无需联网加载。
      http(s) 外链图片保持原样（部分邮箱默认不显示外链图）。

附件: --attach 可重复指定。带附件时，邮件里的图片（刊头、状态横幅、正文插图）
      会自动从 cid 改为 base64 data URI 内联 —— 部分邮箱（如 QQ 邮箱 / Foxmail）
      在带附件的邮件里不解析 cid，图片会掉出正文变成附件。
      代价是 HTML 体积增大约图片的 1.4 倍；Gmail 网页版对 data URI 支持不佳。

设计: 纯白背景、居中细字标、发丝线分割、近乎单色的克制配色。
      PC 端固定 640px（width 属性兜底），
      手机端流式收缩到屏宽（max-width），全部样式内联。

依赖: python3 -m pip install --user markdown ; 本机 Postfix 已配好发信中继。
"""

import argparse
import base64
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import format_datetime, formataddr, make_msgid
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:       # Python < 3.9：只支持 TIMEZONE=+08:00 这类固定偏移写法
    ZoneInfo = None

try:
    import markdown
except ImportError:
    sys.exit("缺少依赖 markdown，请先: python3 -m pip install --user markdown")

USER_DIR = Path.home() / ".config" / "email-report"
CONFIG_PATH = USER_DIR / "config"
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
DEFAULT_TEMPLATE = ASSETS_DIR / "template.html"
SENDMAIL = "/usr/sbin/sendmail"


def find_asset(name: str) -> Path | None:
    """用户目录（~/.config/email-report/）优先，其次技能自带 assets/"""
    for p in (USER_DIR / name, ASSETS_DIR / name):
        if p.is_file():
            return p
    return None


def load_config() -> dict:
    cfg = {}
    if CONFIG_PATH.is_file():
        for line in CONFIG_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()
    return cfg


_cfg = load_config()
DEFAULT_TO = _cfg.get("TO", "")
FROM_ADDR = _cfg.get("FROM", "") or DEFAULT_TO
# 显示名词间用不换行空格(U+00A0)：普通空格会让中文环境的客户端把两个英文单词
# 当人名做"姓前名后"重排（"Claude Code" 显示成 "Code Claude"）
NBSP = "\u00a0"


def resolve_agent(cli_agent: str) -> str:
    """发信工具署名: --agent 参数 > 配置 FROM_NAME(用户固定覆盖) > CLAUDECODE 环境变量 > 'AI'"""
    return (cli_agent.strip()
            or _cfg.get("FROM_NAME", "").strip()
            or ("Claude Code" if os.environ.get("CLAUDECODE") else "AI"))


def resolve_tz():
    """页脚时间与 Date 头用哪个时区: 配置 TIMEZONE > 系统本地时区。

    不直接信 TZ 环境变量: 它很容易被启动命令或远程会话改写（实测
    `TZ="Europe/Oslo" claude` 起的会话里，datetime.now() 全程是奥斯陆时间），
    页脚时间就跟着漂，而报告的读者只认自己那个时区。
    """
    name = _cfg.get("TIMEZONE", "").strip()
    if not name:
        return datetime.now().astimezone().tzinfo
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    m = re.fullmatch(r"(?:UTC|GMT)?\s*([+-])(\d{1,2})(?::?(\d{2}))?", name, re.I)
    if m:
        delta = timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0))
        return timezone(-delta if m.group(1) == "-" else delta)
    print(f"警告: 无法识别 TIMEZONE={name}，改用系统本地时区", file=sys.stderr)
    return datetime.now().astimezone().tzinfo


REPORT_TZ = resolve_tz()


def tz_label(dt: datetime) -> str:
    """UTC+8 / UTC-3:30 这类偏移标签——页脚要让人一眼看出这是哪个时区的时间"""
    off = dt.utcoffset() or timedelta(0)
    minutes = int(off.total_seconds()) // 60
    sign = "-" if minutes < 0 else "+"
    h, m = divmod(abs(minutes), 60)
    return f"UTC{sign}{h}" + (f":{m:02d}" if m else "")


def parse_started(value: str) -> datetime:
    """--started: epoch 秒（date +%s）或 ISO8601；不带时区的按报告时区解释"""
    v = value.strip()
    if re.fullmatch(r"\d{9,11}(\.\d+)?", v):
        return datetime.fromtimestamp(float(v), REPORT_TZ)
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        sys.exit(f"无法解析 --started={value}（需要 epoch 秒或 ISO8601，"
                 "如 1758078000 / 2026-09-17T09:30:00）")
    return dt if dt.tzinfo else dt.replace(tzinfo=REPORT_TZ)


def human_duration(delta: timedelta) -> str:
    """耗时只取最高两位单位: 3 天 4 小时 / 2 小时 13 分 / 45 分 12 秒 / 38 秒"""
    secs = int(delta.total_seconds())
    if secs < 60:
        return f"{secs} 秒"
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins, sec = divmod(rem, 60)
    if days:
        return f"{days} 天" + (f" {hours} 小时" if hours else "")
    if hours:
        return f"{hours} 小时" + (f" {mins} 分" if mins else "")
    return f"{mins} 分" + (f" {sec} 秒" if sec else "")


def pick_masthead(agent: str):
    """按工具名选刊头: masthead-claude / masthead-codex / masthead(通用)，用户目录同名可覆盖"""
    slug = re.sub(r"[^a-z0-9]", "", agent.lower())
    names = []
    if "claude" in slug:
        names.append("masthead-claude.png")
    elif "codex" in slug:
        names.append("masthead-codex.png")
    names.append("masthead.png")
    for n in names:
        found = find_asset(n)
        if found:
            return found
    return None

FONT_TEXT = ("-apple-system,BlinkMacSystemFont,'SF Pro Text','Helvetica Neue',"
             "Helvetica,Arial,'PingFang SC','Hiragino Sans GB','Microsoft YaHei',sans-serif")
FONT_MONO = "'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"
# 标题用衬线：Georgia 是邮件安全字体里最有编辑气质的，中文回退宋体（Apple 设备有 Songti SC）
FONT_SERIF = "Georgia,'Times New Roman','Songti SC',STSong,SimSun,serif"

# 邮件客户端普遍剥离 <style> 块，样式必须内联到每个标签上才可靠。
# 手机端字号以 15px 正文为基准；防缩放的关键是任何元素都不得超过容器宽度
# （pre 折行、长链接/长路径可断行、单元格可断词），否则客户端会整体缩小页面。
# 编辑部档案风：衬线标题、暖墨色系、栏线分节、表头粗墨线。
# 全篇唯一的品牌彩是陶土橙(#d97757 系)，状态戳是唯一的功能彩。
TAG_STYLES = {
    "h1": ("margin:0 0 12px;font-family:" + FONT_SERIF + ";font-size:24px;"
           "line-height:1.35;font-weight:700;color:#1c1917;"),
    "h2": ("margin:32px 0 12px;padding-top:16px;border-top:1px solid #e7e5e4;"
           "font-family:" + FONT_SERIF + ";font-size:19px;line-height:1.4;"
           "font-weight:700;color:#1c1917;"),
    "h3": "margin:22px 0 8px;font-size:15px;font-weight:600;color:#1c1917;",
    "h4": ("margin:18px 0 8px;font-size:12px;font-weight:600;letter-spacing:1.5px;"
           "color:#a8a29e;"),
    "p": "margin:0 0 14px;font-size:15px;line-height:1.85;color:#3f3b36;",
    "ul": "margin:0 0 16px;padding-left:20px;",
    "ol": "margin:0 0 16px;padding-left:20px;",
    "li": "margin:0 0 7px;font-size:15px;line-height:1.8;color:#3f3b36;",
    "a": "color:#c2410c;text-decoration:none;word-break:break-all;",
    "code": ("font-family:" + FONT_MONO + ";font-size:13px;background:#f6f3ef;"
             "border-radius:4px;padding:2px 5px;color:#9a3412;word-break:break-all;"),
    "pre": ("margin:0 0 16px;padding:14px 16px;background:#faf9f7;"
            "border:1px solid #eae7e2;border-radius:8px;"
            "white-space:pre-wrap;word-break:break-word;"),
    "blockquote": ("margin:0 0 16px;padding:2px 0 2px 14px;border-left:2px solid #d97757;"
                   "color:#6b655e;"),
    "table": "border-collapse:collapse;width:100%;margin:0 0 18px;",
    "th": ("text-align:left;padding:9px 10px;font-size:11px;font-weight:700;"
           "letter-spacing:1.2px;color:#78716c;border-top:2px solid #1c1917;"
           "border-bottom:1px solid #d6d3d0;word-break:break-word;"),
    "td": ("padding:10px 10px;font-size:14px;color:#3f3b36;"
           "border-bottom:1px solid #ece9e4;word-break:break-word;"),
    "img": ("max-width:100%;height:auto;border-radius:8px;border:1px solid #eae7e2;"
            "display:block;margin:6px 0 16px;"),
    "hr": "border:none;border-top:1px solid #e7e5e4;margin:26px 0;",
    "strong": "font-weight:600;color:#1c1917;",
}

# 用户样式覆盖：~/.config/email-report/styles.json 逐键覆盖 TAG_STYLES
_styles_file = USER_DIR / "styles.json"
if _styles_file.is_file():
    try:
        _overrides = json.loads(_styles_file.read_text(encoding="utf-8"))
        TAG_STYLES.update({k: v for k, v in _overrides.items() if isinstance(v, str)})
    except ValueError as e:
        print(f"警告: styles.json 解析失败，已忽略: {e}", file=sys.stderr)

# 状态 = 印章：等宽字体、宽字距、细彩边框，呼应"机器盖章确认"的隐喻
STATUS_BADGES = {
    "success": ("#2b8a3e", "任务完成"),
    "partial": ("#b45309", "部分完成"),
    "failed":  ("#c92a2a", "任务失败"),
    "info":    ("#1971c2", "状态报告"),
}


def inline_styles(html: str) -> str:
    for tag, style in TAG_STYLES.items():
        html = re.sub(rf"<{tag}(?=[\s>])", f'<{tag} style="{style}"', html)
    # pre 里的 code 要还原：去掉行内 code 的底色/内边距/彩色，回到正文墨色
    html = re.sub(
        r"(<pre[^>]*>\s*)<code[^>]*>",
        r'\1<code style="font-family:' + FONT_MONO +
        ';font-size:13px;line-height:1.65;color:#1d1d1f;background:none;padding:0;'
        'word-break:break-word;">',
        html,
    )
    return html


def embed_local_images(html: str, base_dir: Path):
    """把本地图片路径改写为 cid: 引用，返回 (html, [(路径, cid), ...])"""
    collected = []

    def repl(m):
        src = m.group("src")
        if src.startswith(("http://", "https://", "cid:", "data:")):
            return m.group(0)
        p = Path(src).expanduser()
        if not p.is_absolute():
            p = base_dir / p
        if not p.is_file():
            print(f"警告: 图片不存在，跳过内嵌: {src}", file=sys.stderr)
            return m.group(0)
        cid = make_msgid(domain="claude.local")[1:-1]
        collected.append((p, cid))
        return m.group(0).replace(src, f"cid:{cid}")

    html = re.sub(r'<img[^>]*?src="(?P<src>[^"]+)"', repl, html)
    return html, collected


def load_template() -> str:
    """用户模板（~/.config/email-report/template.html）优先，否则用技能自带默认"""
    user_tpl = USER_DIR / "template.html"
    if user_tpl.is_file():
        return user_tpl.read_text(encoding="utf-8")
    return DEFAULT_TEMPLATE.read_text(encoding="utf-8")


def build_html(body_html: str, status: str | None, preheader: str, agent: str,
               now: datetime, duration: str) -> str:
    status_line = ""
    if status:
        fg, label = STATUS_BADGES[status]
        if find_asset(f"status-{status}.png"):
            # 状态横幅：预渲染图片（完成=彩纸庆贺/部分=半程线/失败=断线/进度=摩尔斯线），
            # 不受邮件 CSS 限制；{{STATUSIMG}} 由 main 注入 cid
            status_line = (f'<img src="{{{{STATUSIMG}}}}" alt="{label}" width="640" '
                           'style="width:100%;max-width:640px;height:auto;display:block;'
                           'margin:0 0 10px;">')
        else:
            # 找不到横幅图时退回文字戳记
            status_line = (
                f'<div style="margin:0 0 20px;"><span style="display:inline-block;'
                f'font-family:{FONT_MONO};font-size:12px;font-weight:700;'
                f'letter-spacing:3px;color:{fg};border:1.5px solid {fg};'
                f'border-radius:4px;padding:6px 9px 6px 12px;">{label}</span></div>')
    # 用 token 逐个替换而不是 str.format：模板里的 CSS 花括号不需要转义，用户改模板更省心
    tpl = load_template()
    tokens = {
        "{{AGENT}}": agent,
        "{{PREHEADER}}": preheader,
        "{{STATUS_LINE}}": status_line,
        "{{CONTENT}}": body_html,
        "{{HOST}}": socket.gethostname().removesuffix(".local"),
        "{{NOW}}": f"{now:%Y-%m-%d %H:%M} ({tz_label(now)})",
        # 分隔符跟着耗时一起进出（没耗时就整段消失，页脚不留孤立的 ·）；
        # 分隔符两侧留普通空格当断点，耗时本身 nowrap，窄屏不会被劈成两行
        "{{DURATION}}": (f' · <span style="white-space:nowrap;">耗时 {duration}</span>'
                         if duration else ""),
        "{{FONT_TEXT}}": FONT_TEXT,
    }
    for token, value in tokens.items():
        tpl = tpl.replace(token, value)
    return tpl


def main():
    ap = argparse.ArgumentParser(description="发送 HTML 邮件报告")
    ap.add_argument("mdfile", help="Markdown 文件路径，'-' 表示 stdin")
    ap.add_argument("-s", "--subject", required=True, help="邮件主题")
    ap.add_argument("--to", default=DEFAULT_TO,
                    help="收件人（默认读 ~/.config/email-report/config 的 TO）")
    ap.add_argument("--status", choices=sorted(STATUS_BADGES), help="状态标记")
    ap.add_argument("--agent", default="",
                    help="发信的 AI 工具名（如 'Claude Code'、'Codex'），影响发件人名/刊头/页脚署名")
    ap.add_argument("--attach", action="append", default=[], metavar="FILE",
                    help="附件路径，可重复指定；带附件时内嵌图自动改用 data URI")
    ap.add_argument("--started", default="", metavar="TIME",
                    help="任务开始时间（date +%%s 的 epoch 秒，或 ISO8601），页脚据此显示耗时")
    ap.add_argument("--duration", default="", metavar="TEXT",
                    help="直接给定耗时文本（如 '约 2 小时'），优先于 --started")
    args = ap.parse_args()
    agent = resolve_agent(args.agent)

    attachments = [Path(p).expanduser() for p in args.attach]
    for p in attachments:
        if not p.is_file():
            sys.exit(f"找不到附件: {p}")

    if not args.to:
        sys.exit(f"未指定收件人：请用 --to，或在 {CONFIG_PATH} 配置 TO=...\n"
                 "（正常应由 install.sh 自动生成该配置）")
    if not FROM_ADDR:
        sys.exit(f"未配置发件地址：请在 {CONFIG_PATH} 配置 FROM=...（须与 SMTP 登录账号一致）")

    if args.mdfile == "-":
        md_text = sys.stdin.read()
        base_dir = Path.cwd()
    else:
        src = Path(args.mdfile).expanduser()
        if not src.is_file():
            sys.exit(f"找不到 Markdown 文件: {src}")
        md_text = src.read_text(encoding="utf-8")
        base_dir = src.parent

    body = markdown.markdown(md_text, extensions=["extra", "sane_lists"])
    body = inline_styles(body)
    body, images = embed_local_images(body, base_dir)

    plain = md_text.strip()
    preheader = re.sub(r"\s+", " ", re.sub(r"[#*`>\[\]!()\-|]", "", plain))[:90]

    now = datetime.now(REPORT_TZ)
    duration = args.duration.strip()
    if not duration and args.started:
        delta = now - parse_started(args.started)
        if delta.total_seconds() < 0:
            print("警告: --started 晚于当前时间，页脚不显示耗时", file=sys.stderr)
        else:
            duration = human_duration(delta)
    html = build_html(body, args.status, preheader, agent, now, duration)

    # 页眉图：模板含 {{MASTHEAD}} 时注入 cid 引用并作为内嵌附件发送
    if "{{MASTHEAD}}" in html:
        mh = pick_masthead(agent)
        if mh:
            cid = make_msgid(domain="claude.local")[1:-1]
            html = html.replace("{{MASTHEAD}}", f"cid:{cid}")
            images.insert(0, (mh, cid))
        else:
            # 找不到页眉图就移除整个 img 标签，避免收件端裂图
            html = re.sub(r"<img[^>]*\{\{MASTHEAD\}\}[^>]*>", "", html)

    # 状态横幅图：build_html 仅在资产存在时才会写入 {{STATUSIMG}}
    if "{{STATUSIMG}}" in html:
        banner = find_asset(f"status-{args.status}.png")
        cid = make_msgid(domain="claude.local")[1:-1]
        html = html.replace("{{STATUSIMG}}", f"cid:{cid}")
        images.insert(0, (banner, cid))

    sender = formataddr((agent.replace(" ", NBSP), FROM_ADDR))

    if attachments:
        # 带附件时部分邮箱不解析 cid，把图片内联成 data URI（见文件头「附件」）
        for path, cid in images:
            mime = mimetypes.guess_type(str(path))[0] or "image/png"
            b64 = base64.b64encode(path.read_bytes()).decode("ascii")
            html = html.replace(f"cid:{cid}", f"data:{mime};base64,{b64}")
        if "cid:" in html:
            sys.exit("内部错误: 仍有未内联的 cid 引用，收件端会裂图")

        msg = MIMEMultipart("mixed")
        msg["Subject"] = args.subject
        msg["From"] = sender
        msg["To"] = args.to
        msg["Date"] = format_datetime(now)
        alt = MIMEMultipart("alternative")
        alt.attach(MIMEText(plain, "plain", "utf-8"))   # 纯文本兜底（原始 Markdown）
        alt.attach(MIMEText(html, "html", "utf-8"))
        msg.attach(alt)
        for p in attachments:
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            maintype, subtype = ctype.split("/", 1)
            data = p.read_bytes()
            part = (MIMEText(data.decode("utf-8", "replace"), subtype, "utf-8")
                    if maintype == "text" else MIMEApplication(data, _subtype=subtype))
            part.add_header("Content-Disposition", "attachment", filename=p.name)
            msg.attach(part)
    else:
        # 无附件：cid 内嵌，HTML 体积更小
        msg = EmailMessage()
        msg["Subject"] = args.subject
        msg["From"] = sender
        msg["To"] = args.to
        msg["Date"] = format_datetime(now)
        msg.set_content(plain)                      # 纯文本兜底（原始 Markdown）
        msg.add_alternative(html, subtype="html")

        html_part = msg.get_payload()[1]
        for path, cid in images:
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            maintype, subtype = ctype.split("/", 1)
            html_part.add_related(path.read_bytes(), maintype=maintype,
                                  subtype=subtype, cid=f"<{cid}>")

    r = subprocess.run([SENDMAIL, "-t", "-oi"], input=msg.as_bytes(),
                       capture_output=True)
    if r.returncode != 0:
        sys.exit(f"sendmail 提交失败 (exit {r.returncode}): "
                 f"{r.stderr.decode(errors='replace')}")
    detail = []
    if images:
        detail.append(f"内嵌图片 {len(images)} 张"
                      + ("（data URI）" if attachments else ""))
    if attachments:
        kb = sum(p.stat().st_size for p in attachments) // 1024
        detail.append(f"附件 {len(attachments)} 个 / {kb}K")
    print(f"已提交投递: '{args.subject}' -> {args.to}"
          + (f"（{'，'.join(detail)}）" if detail else ""))


if __name__ == "__main__":
    main()
