#!/bin/bash
# mail-me-when-done 卸载：移除 Postfix 中继配置、技能与用户配置。
# 不会删除 main.cf 的时间戳备份（/etc/postfix/main.cf.bak.*），需要可自行清理。
set -euo pipefail

[[ $EUID -ne 0 ]] || { echo "请不要用 sudo 运行（脚本内部会请求 sudo）" >&2; exit 1; }

echo "移除 Postfix 中继配置（需要 sudo）..."
sudo bash <<'ROOT_SCRIPT'
set -euo pipefail
postconf -X relayhost smtp_sasl_auth_enable smtp_sasl_password_maps \
  smtp_sasl_security_options smtp_sasl_mechanism_filter \
  smtp_tls_security_level smtp_tls_wrappermode smtp_generic_maps 2>/dev/null || true
rm -f /etc/postfix/sasl_passwd /etc/postfix/sasl_passwd.db \
      /etc/postfix/generic /etc/postfix/generic.db
postfix reload >/dev/null 2>&1 || true
echo "  Postfix 已恢复为仅本地投递"
ROOT_SCRIPT

rm -rf "$HOME/.claude/skills/email-report"
rm -rf "$HOME/.config/email-report"
echo "  技能与用户配置已删除"
echo "✅ 卸载完成"
