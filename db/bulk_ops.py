# -*- coding: utf-8 -*-
"""Persistent storage for web-panel bulk provisioning batches."""

import time


class BulkOpsMixin:
    def bulk_batch_create(self, admin_username: str, product_id: int, product_name: str,
                          owner_id: int, total: int) -> int:
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO bulk_batches (admin_username, product_id, product_name, owner_id, total, "
                "done, status, created_at) VALUES (?,?,?,?,?,0,'queued',?)",
                (admin_username, product_id, product_name, owner_id, total, int(time.time())),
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
                "cc.user_id, cc.panel_server_id, cc.source "
                "FROM bulk_batch_items i LEFT JOIN custom_configs cc ON cc.id=i.custom_config_id "
                "WHERE i.batch_id=? ORDER BY i.id",
                (batch_id,),
            ).fetchall()

    def bulk_batch_remove_item(self, batch_id: int, item_id: int) -> None:
        with self._get_conn() as conn:
            conn.execute("DELETE FROM bulk_batch_items WHERE batch_id=? AND id=?", (batch_id, item_id))

    def bulk_batch_delete(self, batch_id: int) -> None:
        with self._get_conn() as conn:
            conn.execute("DELETE FROM bulk_batch_items WHERE batch_id=?", (batch_id,))
            conn.execute("DELETE FROM bulk_batches WHERE id=?", (batch_id,))

    def bulk_batch_item_counts(self) -> dict:
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT i.batch_id AS batch_id, COUNT(*) AS n, "
                "SUM(CASE WHEN cc.id IS NOT NULL AND COALESCE(cc.enabled,1)=1 THEN 1 ELSE 0 END) AS active, "
                "SUM(CASE WHEN i.custom_config_id IS NOT NULL AND cc.id IS NULL THEN 1 ELSE 0 END) AS gone "
                "FROM bulk_batch_items i LEFT JOIN custom_configs cc ON cc.id=i.custom_config_id "
                "GROUP BY i.batch_id"
            ).fetchall()
            return {r["batch_id"]: {"n": r["n"], "active": r["active"] or 0, "gone": r["gone"] or 0} for r in rows}
