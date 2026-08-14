#!/bin/bash
# mail-me-when-done 一键安装：
#   1. 把 macOS 自带 Postfix 配成你邮箱的发信中继（支持主流服务商）
#   2. 安装 email-report 技能（支持 Claude Code 与 Codex，可选）
#   3. 发一封测试邮件验证全链路
# 用法：./install.sh   （普通用户运行，脚本内部在需要时请求 sudo）
set -euo pipefail

bold()  { printf '\033[1m%s\033[0m\n' "$*"; }
info()  { printf '\033[36m%s\033[0m\n' "$*"; }
ok()    { printf '\033[32m%s\033[0m\n' "$*"; }
die()   { printf '\033[31m错误: %s\033[0m\n' "$*" >&2; exit 1; }

[[ "$(uname)" == "Darwin" ]] || die "本项目依赖 macOS 自带的 Postfix，仅支持 macOS"
[[ $EUID -ne 0 ]] || die "请不要用 sudo 运行本脚本（脚本内部会在需要时请求 sudo）"
command -v postconf >/dev/null || die "未找到 Postfix（macOS 应自带，请检查系统）"
command -v python3  >/dev/null || die "未找到 python3"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

bold ""
bold "═══ mail-me-when-done 安装向导 ═══"
echo ""

# ── 1. 选择邮箱服务商 ────────────────────────────────────────────
# 格式: 名称|SMTP主机|端口|密码类型提示
PROVIDERS=(
  "QQ 邮箱 / Foxmail|smtp.qq.com|587|授权码（网页版设置 → 账号 → POP3/IMAP/SMTP → 生成授权码）"
  "网易 163 邮箱|smtp.163.com|465|授权密码（网页版设置 → POP3/SMTP/IMAP → 开启服务后生成）"
  "网易 126 邮箱|smtp.126.com|465|授权密码（网页版设置 → POP3/SMTP/IMAP → 开启服务后生成）"
  "Gmail|smtp.gmail.com|587|应用专用密码（需开两步验证，myaccount.google.com → App passwords）"
  "Outlook / Hotmail|smtp-mail.outlook.com|587|应用密码（account.microsoft.com → 安全 → 应用密码）"
  "iCloud 邮箱|smtp.mail.me.com|587|App 专用密码（appleid.apple.com → 登录与安全）"
  "阿里云邮箱|smtp.aliyun.com|465|邮箱密码或授权码（视账户安全设置而定）"
  "自定义 SMTP|||"
)

echo "请选择你的邮箱服务商："
for i in "${!PROVIDERS[@]}"; do
  printf '  %d) %s\n' "$((i+1))" "$(cut -d'|' -f1 <<<"${PROVIDERS[$i]}")"
done
read -rp "序号 [1-${#PROVIDERS[@]}]: " CHOICE
[[ "$CHOICE" =~ ^[0-9]+$ ]] && (( CHOICE >= 1 && CHOICE <= ${#PROVIDERS[@]} )) \
  || die "无效序号: $CHOICE"

IFS='|' read -r P_NAME P_HOST P_PORT P_HINT <<<"${PROVIDERS[$((CHOICE-1))]}"
if [[ -z "$P_HOST" ]]; then
  read -rp "SMTP 主机（如 smtp.example.com）: " P_HOST
  read -rp "SMTP 端口（587=STARTTLS / 465=SSL）: " P_PORT
  P_HINT="你的 SMTP 密码或授权码"
fi
[[ "$P_PORT" == "587" || "$P_PORT" == "465" ]] || die "仅支持 587 或 465 端口"

# ── 2. 账号信息 ──────────────────────────────────────────────────
echo ""
read -rp "邮箱地址（发件与收件都用它）: " ADDR
[[ "$ADDR" == *@* ]] || die "邮箱地址格式不对: $ADDR"
info "密码类型: ${P_HINT}"
read -rsp "请输入（输入不回显，回车结束）: " CODE; echo ""
CODE="${CODE// /}"
[[ -n "$CODE" ]] || die "密码为空"

RELAY="[$P_HOST]:$P_PORT"
WRAP="no"; [[ "$P_PORT" == "465" ]] && WRAP="yes"   # 465 是 SSL 直连(wrappermode)

# ── 3. 配置 Postfix（需要 sudo）─────────────────────────────────
echo ""
bold "配置 Postfix 中继（需要输入你的 macOS 密码）..."
sudo env RELAY="$RELAY" ADDR="$ADDR" CODE="$CODE" WRAP="$WRAP" LOCAL_USER="$USER" \
  bash <<'ROOT_SCRIPT'
set -euo pipefail
BAK="/etc/postfix/main.cf.bak.$(date +%Y%m%d-%H%M%S)"
cp /etc/postfix/main.cf "$BAK"
echo "  已备份 main.cf -> $BAK"

# SASL 密码表（root 600，Postfix 标准做法；密码只落在这里）
umask 077
printf '%s %s:%s\n' "$RELAY" "$ADDR" "$CODE" > /etc/postfix/sasl_passwd
postmap hash:/etc/postfix/sasl_passwd
chmod 600 /etc/postfix/sasl_passwd /etc/postfix/sasl_passwd.db

# 发件人重写：多数服务商要求 From 与登录账号一致，否则拒信
H="$(postconf -h myhostname)"
{
  printf '%s %s\n' "${LOCAL_USER}@${H}"     "$ADDR"
  printf '%s %s\n' "root@${H}"              "$ADDR"
  printf '%s %s\n' "${LOCAL_USER}@localhost" "$ADDR"
  printf '%s %s\n' "root@localhost"         "$ADDR"
} > /etc/postfix/generic
postmap hash:/etc/postfix/generic
chmod 644 /etc/postfix/generic /etc/postfix/generic.db

postconf -e \
  "relayhost = $RELAY" \
  "smtp_sasl_auth_enable = yes" \
  "smtp_sasl_password_maps = hash:/etc/postfix/sasl_passwd" \
  "smtp_sasl_security_options = noanonymous" \
  "smtp_sasl_mechanism_filter = login, plain" \
  "smtp_tls_security_level = encrypt" \
  "smtp_tls_wrappermode = $WRAP" \
  "smtp_generic_maps = hash:/etc/postfix/generic"

postfix reload >/dev/null 2>&1 || true
# 注意：中文全角字符紧跟变量必须用 ${VAR} 花括号——macOS 自带 bash 3.2 会把多字节字符吞进变量名
echo "  Postfix 配置完成（${RELAY}）"
ROOT_SCRIPT

# ── 4. Python 依赖 + 用户配置 ────────────────────────────────────
bold "安装 Python 依赖..."
python3 -m pip install --user --quiet markdown \
  || die "markdown 库安装失败，请手动执行: python3 -m pip install --user markdown"

CONF_DIR="$HOME/.config/email-report"
mkdir -p "$CONF_DIR"
cat > "$CONF_DIR/config" <<EOF
# mail-me-when-done 配置（install.sh 生成）
TO=$ADDR
FROM=$ADDR
FROM_NAME=Claude Code
EOF
ok "  已生成 $CONF_DIR/config"

# ── 5. 安装技能（Claude Code / Codex 均支持） ────────────────────
echo ""
echo "把技能装给哪个 AI 工具？"
echo "  1) Claude Code"
echo "  2) Codex (ChatGPT)"
echo "  3) 两个都装"
echo "  4) 都不装（只配邮局与发送脚本，稍后按 README 手动装给其他工具）"
read -rp "序号 [1-4]（默认 1）: " TOOL_CHOICE
TOOL_CHOICE="${TOOL_CHOICE:-1}"

SKILL_BASES=""
case "$TOOL_CHOICE" in
  1) SKILL_BASES="$HOME/.claude/skills" ;;
  2) SKILL_BASES="$HOME/.codex/skills" ;;
  3) SKILL_BASES="$HOME/.claude/skills $HOME/.codex/skills" ;;
  4) SKILL_BASES="" ;;
  *) die "无效序号: $TOOL_CHOICE" ;;
esac

FIRST_SKILL=""
for base in $SKILL_BASES; do
  mkdir -p "$base"
  dst="$base/email-report"
  rm -rf "$dst"
  cp -R "$SCRIPT_DIR/skill" "$dst"
  ok "  技能已安装到 $dst"
  [[ -n "$FIRST_SKILL" ]] || FIRST_SKILL="$dst"
done
if [[ "$TOOL_CHOICE" == "2" || "$TOOL_CHOICE" == "3" ]] && ! command -v codex >/dev/null 2>&1; then
  echo "  提示: 未检测到 codex 命令；技能已就位，Codex 装好后即可用"
fi

# ── 6. 发测试邮件验证全链路 ──────────────────────────────────────
SENDER="${FIRST_SKILL:-$SCRIPT_DIR/skill}/scripts/send_report.py"
bold "发送测试邮件..."
printf '**mail-me-when-done 安装成功。**\n\n以后对你的 AI 编码工具说"做完邮件通知我"，任务结束时你就会收到这样的报告邮件。\n\n- 手动发送: `echo "内容" | mail -s "标题" %s`\n- 富文本报告: `python3 %s report.md -s "主题"`\n' "$ADDR" "$SENDER" \
  | python3 "$SENDER" - -s "[mail-me-when-done] 安装成功" --status success

sleep 5
if mailq | grep -q "empty"; then
  ok ""
  ok "✅ 全部完成！测试邮件已交给 ${P_NAME} 服务器，请到 ${ADDR} 收件箱确认。"
else
  echo ""
  echo "⚠️  邮件仍在本地队列中，可能是密码错误或网络问题。排查："
  echo "    mailq            # 看滞留原因"
  echo "    列出的原因常见为认证失败(535)→ 重新生成授权码后重跑本脚本"
fi
