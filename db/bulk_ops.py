# -*- coding: utf-8 -*-
"""Persistent storage for web-panel bulk provisioning batches."""

import time


class BulkOpsMixin:
    def bulk_batch_create(self, admin_username: str, product_id: int, product_name: str,
                          owner_id: int, total: int, name_template: str = "", name_start: int = 1) -> int:
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO bulk_batches (admin_username, product_id, product_name, owner_id, total, "
                "done, status, created_at, name_template, name_start) VALUES (?,?,?,?,?,0,'queued',?,?,?)",
                (admin_username, product_id, product_name, owner_id, total, int(time.time()),
                 name_template, name_start),
            )
            return cur.lastrowid

    def bulk_batch_add_items(self, batch_id: int, items: list) -> None:
        if not items:
            return
        with self._get_conn() as conn:
            conn.executemany(
                "INSERT INTO bulk_batch_items (batch_id, custom_config_id, ssh_account_id, username, link) "
                "VALUES (?,?,?,?,?)",
                [(batch_id, i.get("custom_config_id"), i.get("ssh_account_id"),
                  i.get("username") or "", i.get("link") or "") for i in items],
            )
            conn.execute(
                "UPDATE bulk_batches SET done=done+? WHERE id=?",
                (len(items), batch_id),
            )

    def bulk_batch_update(self, batch_id: int, **fields) -> None:
        allowed = {"status", "error", "finished_at", "label", "total"}
        cols = [k for k in fields if k in allowed]
        if not cols:
            return
        with self._get_conn() as conn:
            conn.execute(
                f"UPDATE bulk_batches SET {', '.join(c + '=?' for c in cols)} WHERE id=?",
                [fields[c] for c in cols] + [batch_id],
            )

    def bulk_batch_get(self, batch_id: int):
        with self._get_conn() as conn:
            return conn.execute("SELECT * FROM bulk_batches WHERE id=?", (batch_id,)).fetchone()

    def bulk_batch_list(self, limit: int = 100) -> list:
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT * FROM bulk_batches ORDER BY created_at DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()

    def bulk_batch_items(self, batch_id: int) -> list:
        """Items joined with the live service row (NULL columns if the service was deleted)."""
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT i.id AS item_id, i.custom_config_id, i.ssh_account_id, i.username AS item_username, "
                "i.link AS saved_link, cc.id AS cc_id, cc.username AS cc_username, cc.display_name, "
                "cc.subscription_url, cc.enabled, cc.status, cc.expires_at, cc.volume_gb, cc.duration_days, "
                "cc.user_id, cc.panel_server_id, cc.source, "
                "ns.id AS ns_id, ns.status AS ns_status, ns.user_id AS ns_user_id, ns.quota_pool_id AS ns_pool_id, "
                "ns.expires_at AS ns_expires_at, ns.volume_gb AS ns_volume_gb, ns.duration_days AS ns_duration_days, "
                "(SELECT COUNT(*) FROM ssh_accounts x WHERE x.node_subscription_id=ns.id AND x.status='active') AS ns_active "
                "FROM bulk_batch_items i LEFT JOIN custom_configs cc ON cc.id=i.custom_config_id "
                "LEFT JOIN ssh_accounts sa ON i.custom_config_id IS NULL AND sa.account_id=i.ssh_account_id "
                "LEFT JOIN node_subscriptions ns ON ns.id=sa.node_subscription_id "
                "WHERE i.batch_id=? ORDER BY i.id",
                (batch_id,),
            ).fetchall()

    def bulk_batch_units(self, batch_id: int) -> list:
        """One entry per sold unit; rows of the same node subscription are merged."""
        units = {}
        for row in self.bulk_batch_items(batch_id):
            if row["custom_config_id"]:
                key = ("cc", row["custom_config_id"])
            elif row["ns_id"]:
                key = ("ns", row["ns_id"])
            else:
                key = ("link", row["saved_link"] or row["item_id"])
            if key in units:
                units[key]["item_ids"].append(row["item_id"])
                continue
            unit = dict(row)
            unit["item_ids"] = [row["item_id"]]
            units[key] = unit
        return list(units.values())

    def bulk_batch_remove_item(self, batch_id: int, item_id: int) -> None:
        with self._get_conn() as conn:
            conn.execute("DELETE FROM bulk_batch_items WHERE batch_id=? AND id=?", (batch_id, item_id))

    def bulk_batch_delete(self, batch_id: int) -> None:
        with self._get_conn() as conn:
            conn.execute("DELETE FROM bulk_batch_items WHERE batch_id=?", (batch_id,))
            conn.execute("DELETE FROM bulk_batches WHERE id=?", (batch_id,))

    def bulk_batch_item_counts(self) -> dict:
        with self._get_conn() as conn:
            ids = [r["batch_id"] for r in conn.execute("SELECT DISTINCT batch_id FROM bulk_batch_items").fetchall()]
        out = {}
        for batch_id in ids:
            states = [bulk_unit_state(u) for u in self.bulk_batch_units(batch_id)]
            out[batch_id] = {"n": len(states), "active": states.count("on"), "gone": states.count("gone")}
        return out


def bulk_unit_state(unit) -> str:
    """'on' | 'off' | 'gone' | 'unknown'."""
    if unit["custom_config_id"]:
        if not unit["cc_id"]:
            return "gone"
        return "on" if unit["enabled"] is None or unit["enabled"] == 1 else "off"
    if unit["ns_id"]:
        if unit["ns_status"] != "active":
            return "gone"
        return "on" if unit["ns_active"] else "off"
    return "unknown"
