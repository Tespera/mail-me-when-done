#!/bin/bash
# mail-me-when-done 一键安装：
#   1. 把 macOS 自带 Postfix 配成你邮箱的发信中继（支持主流服务商）
#   2. 安装 email-report 技能（支持 Claude Code 与 Codex，可选）
#   3. 发一封测试邮件验证全链路
# 用法：./install.sh   （普通用户运行，脚本内部在需要时请求 sudo）
#
# 注意：本脚本运行于 macOS 自带的 bash 3.2——中文等全角字符紧跟变量时
#       必须写 ${VAR} 花括号，否则多字节字符会被吞进变量名。
set -euo pipefail

# ── 终端配色（输出被重定向时自动关闭） ──────────────────────────
if [[ -t 1 ]]; then
  R=$'\033[0m'; B=$'\033[1m'; D=$'\033[2m'
  OR=$'\033[38;5;209m'   # 陶土橙（品牌色）
  GR=$'\033[32m'; YE=$'\033[33m'; RE=$'\033[31m'; CY=$'\033[36m'
else
  R=""; B=""; D=""; OR=""; GR=""; YE=""; RE=""; CY=""
fi

step() { printf '\n%s %s\n' "${OR}◆${R}" "${B}$*${R}"
         printf '%s\n' "${D}──────────────────────────────────────────────${R}"; }
ok()   { printf '  %s %s\n' "${GR}✓${R}" "$*"; }
warn() { printf '  %s %s\n' "${YE}⚠${R}" "$*"; }
die()  { printf '  %s\n' "${RE}✗ 错误: $*${R}" >&2; exit 1; }

[[ "$(uname)" == "Darwin" ]] || die "本项目依赖 macOS 自带的 Postfix，仅支持 macOS"
[[ $EUID -ne 0 ]] || die "请不要用 sudo 运行本脚本（脚本内部会在需要时请求 sudo）"
command -v postconf >/dev/null || die "未找到 Postfix（macOS 应自带，请检查系统）"
command -v python3  >/dev/null || die "未找到 python3"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

printf '\n'
printf '  %s %s  📮\n' "${OR}✻${R}" "${B}mail-me-when-done${R}"
printf '  %s\n' "${D}唤醒 Mac 里沉睡的邮局，让 AI 做完活给你写信${R}"

# ── 1. 选择邮箱服务商 ────────────────────────────────────────────
step "第 1 步 · 选择邮箱服务商  📫"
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

for i in "${!PROVIDERS[@]}"; do
  name="$(cut -d'|' -f1 <<<"${PROVIDERS[$i]}")"
  host="$(cut -d'|' -f2 <<<"${PROVIDERS[$i]}")"
  if [[ -n "$host" ]]; then
    printf '  %s%d)%s %s  %s\n' "$CY" "$((i+1))" "$R" "$name" "${D}${host}${R}"
  else
    printf '  %s%d)%s %s\n' "$CY" "$((i+1))" "$R" "$name"
  fi
done
printf '\n'
read -rp "  ${CY}❯${R} 序号 [1-${#PROVIDERS[@]}]: " CHOICE
[[ "$CHOICE" =~ ^[0-9]+$ ]] && (( CHOICE >= 1 && CHOICE <= ${#PROVIDERS[@]} )) \
  || die "无效序号: $CHOICE"

IFS='|' read -r P_NAME P_HOST P_PORT P_HINT <<<"${PROVIDERS[$((CHOICE-1))]}"
if [[ -z "$P_HOST" ]]; then
  read -rp "  ${CY}❯${R} SMTP 主机（如 smtp.example.com）: " P_HOST
  read -rp "  ${CY}❯${R} SMTP 端口（587=STARTTLS / 465=SSL）: " P_PORT
  P_HINT="你的 SMTP 密码或授权码"
fi
[[ "$P_PORT" == "587" || "$P_PORT" == "465" ]] || die "仅支持 587 或 465 端口"
ok "已选择 ${P_NAME}"

# ── 2. 账号信息 ──────────────────────────────────────────────────
step "第 2 步 · 填写账号  🔑"
read -rp "  ${CY}❯${R} 邮箱地址（发件与收件都用它）: " ADDR
[[ "$ADDR" == *@* ]] || die "邮箱地址格式不对: $ADDR"
printf '  %s\n' "${D}💡 ${P_HINT}${R}"
read -rsp "  ${CY}❯${R} 请输入（不会回显，回车结束）: " CODE; printf '\n'
CODE="${CODE// /}"
[[ -n "$CODE" ]] || die "密码为空"

RELAY="[$P_HOST]:$P_PORT"
WRAP="no"; [[ "$P_PORT" == "465" ]] && WRAP="yes"   # 465 是 SSL 直连(wrappermode)

# ── 3. 配置 Postfix（需要 sudo）─────────────────────────────────
step "第 3 步 · 唤醒邮局（配置 Postfix 中继）  📮"
printf '  %s\n' "${D}接下来需要输入你的 macOS 登录密码（sudo）${R}"
sudo env RELAY="$RELAY" ADDR="$ADDR" CODE="$CODE" WRAP="$WRAP" LOCAL_USER="$USER" \
  C_OK="$GR" C_R="$R" bash <<'ROOT_SCRIPT'
set -euo pipefail
BAK="/etc/postfix/main.cf.bak.$(date +%Y%m%d-%H%M%S)"
cp /etc/postfix/main.cf "$BAK"
echo "  ${C_OK}✓${C_R} 已备份 main.cf -> ${BAK}"

# SASL 密码表（root 600，Postfix 标准做法；密码只落在这里）
umask 077
printf '%s %s:%s\n' "$RELAY" "$ADDR" "$CODE" > /etc/postfix/sasl_passwd
postmap hash:/etc/postfix/sasl_passwd
chmod 600 /etc/postfix/sasl_passwd /etc/postfix/sasl_passwd.db
echo "  ${C_OK}✓${C_R} 授权码已写入密码表（root 600）"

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
echo "  ${C_OK}✓${C_R} 发件人重写表已生成"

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
echo "  ${C_OK}✓${C_R} 邮局已唤醒（中继 ${RELAY}）"
ROOT_SCRIPT

# Python 依赖 + 用户配置
python3 -m pip install --user --quiet --disable-pip-version-check markdown \
  || die "markdown 库安装失败，请手动执行: python3 -m pip install --user markdown"
ok "Python 依赖就绪（markdown）"

CONF_DIR="$HOME/.config/email-report"
mkdir -p "$CONF_DIR"
# 重装不该抹掉用户自己填过的时区（这一行是手写的，不是向导问出来的）
PREV_TZ=""
[ -f "$CONF_DIR/config" ] && PREV_TZ=$(sed -n 's/^TIMEZONE=//p' "$CONF_DIR/config" | head -1)
cat > "$CONF_DIR/config" <<EOF
# mail-me-when-done 配置（install.sh 生成）
TO=$ADDR
FROM=$ADDR
# 发件人显示名默认随发信的 AI 工具自动切换（Claude Code / Codex …）；
# 想固定成某个名字就在下一行填上
FROM_NAME=
# 页脚时间与邮件 Date 头用哪个时区（IANA 名或 +08:00 这类偏移）。
# 留空=跟随系统本地时区；AI 工具常被 TZ 环境变量带偏，填死更稳
TIMEZONE=$PREV_TZ
EOF
ok "已生成 ${CONF_DIR}/config"

# ── 4. 安装技能（Claude Code / Codex 均支持） ────────────────────
step "第 4 步 · 安装 AI 技能  🧩"
printf '  %s1)%s Claude Code\n'  "$CY" "$R"
printf '  %s2)%s Codex %s(ChatGPT)%s\n' "$CY" "$R" "$D" "$R"
printf '  %s3)%s 两个都装\n'     "$CY" "$R"
printf '  %s4)%s 都不装 %s（只配邮局与发送脚本，稍后按 README 手动装给其他工具）%s\n' "$CY" "$R" "$D" "$R"
printf '\n'
read -rp "  ${CY}❯${R} 序号 [1-4]（默认 1）: " TOOL_CHOICE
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
  ok "技能已安装到 ${dst}"
  [[ -n "$FIRST_SKILL" ]] || FIRST_SKILL="$dst"
done
if [[ "$TOOL_CHOICE" == "2" || "$TOOL_CHOICE" == "3" ]] && ! command -v codex >/dev/null 2>&1; then
  warn "未检测到 codex 命令；技能已就位，Codex 装好后即可用"
fi

# ── 5. 发测试邮件验证全链路 ──────────────────────────────────────
step "第 5 步 · 发送测试邮件  ✉️"
SENDER="${FIRST_SKILL:-$SCRIPT_DIR/skill}/scripts/send_report.py"
printf '**mail-me-when-done 安装成功。**\n\n以后对你的 AI 编码工具说"做完邮件通知我"，任务结束时你就会收到这样的报告邮件。\n\n- 手动发送: `echo "内容" | mail -s "标题" %s`\n- 富文本报告: `python3 %s report.md -s "主题"`\n' "$ADDR" "$SENDER" \
  | python3 "$SENDER" - -s "[mail-me-when-done] 安装成功" --status success

sleep 5
if mailq | grep -q "empty"; then
  printf '\n%s\n' "${D}──────────────────────────────────────────────${R}"
  printf '  🎉 %s全部完成！%s测试邮件已交给 %s 服务器\n' "${GR}${B}" "$R" "${P_NAME}"
  printf '  ✉️  去收件箱确认: %s\n' "${B}${ADDR}${R}"
  printf '  💡 现在就能试了，对你的 AI 说一句: %s\n\n' "${B}\"做完邮件通知我\"${R}"
else
  printf '\n'
  warn "邮件仍在本地队列中，可能是授权码错误或网络问题。排查："
  printf '  %s\n' "${D}mailq            # 看滞留原因；535 = 认证失败 → 重新生成授权码后重跑本脚本${R}"
fi
