#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
send_report.py — 把 Markdown 报告渲染成 Apple 风格 HTML 邮件，经本机 Postfix 发送。
mail-me-when-done 项目核心脚本: https://github.com/<your-name>/mail-me-when-done

用法:
    python3 send_report.py report.md -s "邮件主题"
    python3 send_report.py report.md -s "主题" --status success
    cat report.md | python3 send_report.py - -s "主题"

参数:
    report.md            Markdown 文件路径（'-' 表示从 stdin 读取）
    -s / --subject       邮件主题（必填）
    --to                 收件人（默认读配置文件）
    --status             可选状态标记: success / partial / failed / info

配置文件 ~/.config/email-report/config（install.sh 自动生成）:
    TO=you@example.com          # 默认收件人
    FROM=you@example.com        # 发件地址，必须与 SMTP 登录账号一致
    FROM_NAME=Claude Code       # 发件人显示名

图片: Markdown 里用本地路径引用（![说明](/绝对路径/xxx.png)），
      会自动内嵌进邮件（cid 附件），收件端无需联网加载。
      http(s) 外链图片保持原样（部分邮箱默认不显示外链图）。

设计: 参照 Apple 官方事务性邮件——纯白背景、居中细字标、发丝线分割、
      近乎单色的克制配色。PC 端固定 640px（width 属性兜底），
      手机端流式收缩到屏宽（max-width），全部样式内联。

依赖: python3 -m pip install --user markdown ; 本机 Postfix 已配好发信中继。
"""

import argparse
import mimetypes
import re
import socket
import subprocess
import sys
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

try:
    import markdown
except ImportError:
    sys.exit("缺少依赖 markdown，请先: python3 -m pip install --user markdown")

CONFIG_PATH = Path.home() / ".config" / "email-report" / "config"
SENDMAIL = "/usr/sbin/sendmail"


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
FROM_NAME = (_cfg.get("FROM_NAME", "") or "Claude Code").replace(" ", "\u00a0")

FONT_TEXT = ("-apple-system,BlinkMacSystemFont,'SF Pro Text','Helvetica Neue',"
             "Helvetica,Arial,'PingFang SC','Hiragino Sans GB','Microsoft YaHei',sans-serif")
FONT_MONO = "'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"

# 邮件客户端普遍剥离 <style> 块，样式必须内联到每个标签上才可靠。
# 手机端字号以 15px 正文为基准；防缩放的关键是任何元素都不得超过容器宽度
# （pre 折行、长链接/长路径可断行、单元格可断词），否则客户端会整体缩小页面。
TAG_STYLES = {
    "h1": ("margin:0 0 14px;font-size:23px;line-height:1.3;font-weight:700;"
           "letter-spacing:-0.3px;color:#1d1d1f;"),
    "h2": ("margin:30px 0 10px;font-size:18px;line-height:1.35;font-weight:700;"
           "letter-spacing:-0.2px;color:#1d1d1f;"),
    "h3": "margin:22px 0 8px;font-size:16px;font-weight:600;color:#1d1d1f;",
    "h4": ("margin:18px 0 8px;font-size:13px;font-weight:600;letter-spacing:0.5px;"
           "color:#86868b;"),
    "p": "margin:0 0 14px;font-size:15px;line-height:1.8;color:#3a3a3c;",
    "ul": "margin:0 0 16px;padding-left:20px;",
    "ol": "margin:0 0 16px;padding-left:20px;",
    "li": "margin:0 0 6px;font-size:15px;line-height:1.8;color:#3a3a3c;",
    "a": "color:#0066cc;text-decoration:none;word-break:break-all;",
    "code": ("font-family:" + FONT_MONO + ";font-size:13px;background:#f5f5f7;"
             "border-radius:4px;padding:2px 5px;color:#ad3da4;word-break:break-all;"),
    "pre": ("margin:0 0 16px;padding:14px 16px;background:#f5f5f7;border-radius:10px;"
            "white-space:pre-wrap;word-break:break-word;"),
    "blockquote": ("margin:0 0 16px;padding:2px 0 2px 14px;border-left:2px solid #d2d2d7;"
                   "color:#6e6e73;"),
    "table": "border-collapse:collapse;width:100%;margin:0 0 18px;",
    "th": ("text-align:left;padding:8px 10px;font-size:12px;font-weight:600;"
           "letter-spacing:0.6px;color:#86868b;border-bottom:1px solid #d2d2d7;"
           "word-break:break-word;"),
    "td": ("padding:10px 10px;font-size:14px;color:#3a3a3c;"
           "border-bottom:1px solid #e8e8ed;word-break:break-word;"),
    "img": "max-width:100%;height:auto;border-radius:10px;display:block;margin:6px 0 16px;",
    "hr": "border:none;border-top:1px solid #e8e8ed;margin:26px 0;",
    "strong": "font-weight:600;color:#1d1d1f;",
}

# 状态只用一枚色点 + 小字（药丸徽章太"产品营销"，事务邮件克制为上）
STATUS_BADGES = {
    "success": ("#248a3d", "●&nbsp;&nbsp;任务完成"),
    "partial": ("#b25000", "●&nbsp;&nbsp;部分完成"),
    "failed":  ("#d70015", "●&nbsp;&nbsp;任务失败"),
    "info":    ("#0071e3", "●&nbsp;&nbsp;状态报告"),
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


def build_html(body_html: str, subject: str, status: str | None, preheader: str) -> str:
    status_line = ""
    if status:
        fg, label = STATUS_BADGES[status]
        status_line = (f'<p style="margin:0 0 16px;font-size:12px;font-weight:600;'
                       f'letter-spacing:2px;color:{fg};">{label}</p>')
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    host = socket.gethostname().removesuffix(".local")
    return f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#ffffff;font-family:{FONT_TEXT};
             -webkit-text-size-adjust:100%;text-size-adjust:100%;">
<div style="display:none;max-height:0;overflow:hidden;">{preheader}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#ffffff;">
<tr><td align="center" style="padding:44px 20px 40px;">
  <table role="presentation" width="640" cellpadding="0" cellspacing="0"
         style="width:100%;max-width:640px;">
    <tr><td align="center" style="padding:0 0 24px;border-bottom:1px solid #e8e8ed;">
      <span style="font-size:11px;font-weight:600;letter-spacing:3px;color:#86868b;
                   font-family:{FONT_TEXT};">✻&nbsp;&nbsp;CLAUDE&nbsp;CODE</span>
    </td></tr>
    <tr><td style="padding:36px 2px 12px;font-family:{FONT_TEXT};">
      {status_line}
      {body_html}
    </td></tr>
    <tr><td align="center" style="border-top:1px solid #e8e8ed;padding:22px 2px 0;">
      <p style="margin:0;font-size:12px;line-height:1.7;color:#a1a1a6;">
        由 {host} 上的 Claude Code 自动发送<br>{now}</p>
    </td></tr>
  </table>
</td></tr>
</table>
</body></html>"""


def main():
    ap = argparse.ArgumentParser(description="发送 Apple 风格 HTML 邮件报告")
    ap.add_argument("mdfile", help="Markdown 文件路径，'-' 表示 stdin")
    ap.add_argument("-s", "--subject", required=True, help="邮件主题")
    ap.add_argument("--to", default=DEFAULT_TO,
                    help="收件人（默认读 ~/.config/email-report/config 的 TO）")
    ap.add_argument("--status", choices=sorted(STATUS_BADGES), help="状态标记")
    args = ap.parse_args()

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
    html = build_html(body, args.subject, args.status, preheader)

    msg = EmailMessage()
    msg["Subject"] = args.subject
    msg["From"] = formataddr((FROM_NAME, FROM_ADDR))
    msg["To"] = args.to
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
    print(f"已提交投递: '{args.subject}' -> {args.to}"
          f"{f'（内嵌图片 {len(images)} 张）' if images else ''}")


if __name__ == "__main__":
    main()
