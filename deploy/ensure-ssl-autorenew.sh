#!/bin/bash

if [ "$(id -u)" -ne 0 ]; then
    exec sudo -n bash "$0" "$@"
fi

command -v certbot >/dev/null 2>&1 || exit 0
command -v systemctl >/dev/null 2>&1 || HAVE_SYSTEMD=0

HOOK_DIR=/etc/letsencrypt/renewal-hooks
RENEWAL_DIR=/etc/letsencrypt/renewal
mkdir -p "$HOOK_DIR/deploy"

cat > "$HOOK_DIR/deploy/shopvpn-reload.sh" <<'EOF'
#!/bin/sh
if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet nginx; then
    nginx -t >/dev/null 2>&1 && systemctl reload nginx
fi
exit 0
EOF
chmod 755 "$HOOK_DIR/deploy/shopvpn-reload.sh"

if [ -d "$RENEWAL_DIR" ]; then
    for conf in "$RENEWAL_DIR"/*.conf; do
        [ -f "$conf" ] || continue
        grep -q -E '^authenticator[[:space:]]*=[[:space:]]*standalone' "$conf" || continue
        grep -q -E '^pre_hook' "$conf" && continue
        if grep -q '^\[renewalparams\]' "$conf"; then
            sed -i '/^\[renewalparams\]/a pre_hook = systemctl stop nginx || true\npost_hook = systemctl start nginx || true' "$conf"
        fi
    done
fi

[ "${HAVE_SYSTEMD:-1}" = "0" ] && exit 0

active=0
for unit in certbot.timer snap.certbot.renew.timer; do
    if systemctl list-unit-files "$unit" 2>/dev/null | grep -q "^$unit"; then
        systemctl unmask "$unit" >/dev/null 2>&1
        systemctl enable --now "$unit" >/dev/null 2>&1
        systemctl is-active --quiet "$unit" && active=1
    fi
done

if [ "$active" = "0" ]; then
    cat > /etc/systemd/system/shopvpn-ssl-renew.service <<'EOF'
[Unit]
Description=ShopVPN SSL certificate renewal

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'certbot renew --quiet'
EOF
    cat > /etc/systemd/system/shopvpn-ssl-renew.timer <<'EOF'
[Unit]
Description=ShopVPN SSL certificate renewal (twice daily)

[Timer]
OnCalendar=*-*-* 03,15:00:00
RandomizedDelaySec=1800
Persistent=true

[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    systemctl enable --now shopvpn-ssl-renew.timer >/dev/null 2>&1
    systemctl is-active --quiet shopvpn-ssl-renew.timer && active=1
fi

[ "$active" = "1" ] && exit 0
exit 1
