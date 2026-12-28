"""ShopVPN 10.7.0 W-UI ZIP regression tests. OpenAI Codex, 2026-12-26."""
import os
import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

import test_wui_delivery_fixes as base
import config_delivery as bot_delivery
import delivery_extras
from admin_panel import config_delivery_web as web_delivery
from admin_panel import server as admin
from panel_providers.wui_provider import extract_config_files


class ZipPolicyTests(base.DbCase):
    owner = "https://p.invalid/owner"

    def setUp(self):
        with patch("bulk_gifts.ensure_worker"):
            super().setUp()
        self.addCleanup(self.db.close)
        self.archive = base.make_zip({"a.conf": base.WG, "b.ovpn": base.OVPN,
                                      "c.conf": base.WG + "Jc = 4\n"})
        self.provider = MagicMock()
        self.provider.get_config_zip = AsyncMock(return_value=self.archive)
        self.provider.get_config_files = AsyncMock(return_value=extract_config_files(self.archive))
        self.db.update_panel_server(self.panel, wui_send_zip=1)
        for p in (patch("panel_providers.get_provider", return_value=self.provider),
                  patch("panel_resync.heal_config", new=AsyncMock()), patch.object(admin, "db", self.db)):
            p.start()
            self.addCleanup(p.stop)

    def off(self, *args, **kwargs):
        self.db.update_panel_server(self.panel, wui_send_zip=0)

    async def names(self):
        return [d["filename"] for d in await delivery_extras.collect_vpn_files(self.db, self.owner)]

    async def test_basic_and_advanced_save_false_and_return_persisted_state(self):
        for model, handler in ((admin.PanelServerUpdateBody, admin.api_update_panel_server),
                               (admin.PanelServerAdvancedBody, admin.api_panel_server_advanced_update)):
            for on in (False, True, False):
                result = await handler(self.panel, model(wui_send_zip=on), admin={"id": 1})
                self.assertEqual(await self.names(), ["buyer-configs.zip"] if on else [])
                self.assertIs(result["wui_send_zip"], on)
                self.assertIs((await admin.api_panel_server_advanced(self.panel, admin={"id": 1}))["wui_send_zip"], on)

    async def test_save_other_fields_preserves_toggle_and_neighbors(self):
        other = self.db.add_panel_server("other", "wui", "https://q.invalid", "u", "p")
        await admin.api_update_panel_server(self.panel, admin.PanelServerUpdateBody(name="edited"), admin={"id": 1})
        self.assertEqual(await self.names(), ["buyer-configs.zip"])
        self.assertFalse(self.db.get_panel_server(other)["wui_send_zip"])
        self.off()
        await admin.api_panel_server_advanced_update(self.panel, admin.PanelServerAdvancedBody(allow_buy=True), admin={"id": 1})
        self.assertEqual(await self.names(), [])

    async def test_disabled_during_download_discards_archive_without_refetching(self):
        def download(*_):
            self.off()
            return self.archive
        self.provider.get_config_zip.side_effect = download
        self.assertEqual(await self.names(), [])
        self.provider.get_config_files.assert_not_awaited()

    async def test_disabled_after_header_in_bot(self):
        bot = MagicMock(send_message=AsyncMock(side_effect=self.off), send_document=AsyncMock())
        await bot_delivery._send_vpn_files(bot, 1, self.owner, self.db)
        self.assertEqual([c.args[1].filename for c in bot.send_document.await_args_list], [])

    async def test_disabled_during_bot_rate_limit(self):
        def upload(*_args, **_kwargs):
            if self.db.get_panel_server(self.panel)["wui_send_zip"]:
                self.off()
                error = RuntimeError("429")
                error.retry_after = 0
                raise error
        bot = MagicMock(send_message=AsyncMock(), send_document=AsyncMock(side_effect=upload))
        await bot_delivery._send_vpn_files(bot, 1, self.owner, self.db)
        self.assertEqual([c.args[1].filename for c in bot.send_document.await_args_list],
                         ["buyer-configs.zip"])

    async def test_web_header_before_single_and_multi_user_files(self):
        async def message(_token, _chat, text, **_kwargs):
            if text.startswith("📎"):
                self.off()
            return True
        for grouped in (False, True):
            self.db.update_panel_server(self.panel, wui_send_zip=1)
            with patch.object(web_delivery, "tg_send", new=message), \
                    patch.object(web_delivery, "tg_send_doc", new=AsyncMock()) as doc, \
                    patch.object(web_delivery, "prepare_delivery", new=AsyncMock(return_value=("ok", []))), \
                    patch.object(web_delivery, "prepare_group_delivery", new=AsyncMock(return_value=("ok", []))), \
                    patch.object(web_delivery, "qr_bytes_with_fallback", new=AsyncMock(return_value=None)), \
                    patch.object(bot_delivery, "notify_delivered_subscription", new=AsyncMock()):
                await web_delivery.deliver_config_to_user_web(1, "plan", self.urls if grouped else [self.owner], db=self.db)
                self.assertEqual([c.args[3] for c in doc.await_args_list], [])

    async def test_reseller_copy_follows_owner_even_when_stored_value_is_old(self):
        source = os.path.join(self.tmp.name, "owner.db")
        with sqlite3.connect(source) as conn:
            conn.execute("CREATE TABLE panel_servers (id, panel_type, api_url, wui_send_zip)")
            conn.execute("INSERT INTO panel_servers VALUES (27, 'wui', 'https://p.invalid', 0)")
        conn.close()
        with self.db._get_conn() as local:
            local.execute("UPDATE panel_servers SET is_mirror=1, mirror_source_id=27 WHERE id=?", (self.panel,))
        with patch("config.DB_PATH", source):
            self.assertEqual(await self.names(), [])
            self.provider.get_config_zip.assert_not_awaited()
            with sqlite3.connect(source) as conn:
                conn.execute("UPDATE panel_servers SET wui_send_zip=1 WHERE id=27")
            conn.close()
            self.assertEqual(await self.names(), ["buyer-configs.zip"])
        with patch("config.DB_PATH", source + ".missing"):
            self.assertEqual(await self.names(), [])
            self.assertFalse(os.path.exists(source + ".missing"))

    async def test_purchase_uses_order_panel_when_two_records_share_an_upstream(self):
        self.off()
        other = self.db.add_panel_server("other", "wui", "https://q.invalid", "u", "p")
        self.db.update_panel_server(other, wui_send_zip=1)
        with self.db._get_conn() as conn:
            conn.execute("UPDATE custom_configs SET order_id=12 WHERE id=?", (self.cid,))
        self.db.add_custom_config(1, other, "second", 1, 30, self.owner, order_id=18)
        bot = MagicMock(token="123:test", send_message=AsyncMock(), send_document=AsyncMock())
        with patch.object(bot_delivery, "notify_delivered_subscription", new=AsyncMock()), \
                patch.object(bot_delivery, "prepare_group_delivery", new=AsyncMock(return_value=("ok", []))), \
                patch.object(web_delivery, "prepare_group_delivery", new=AsyncMock(return_value=("ok", []))), \
                patch.object(web_delivery, "tg_send", new=AsyncMock(return_value=True)), \
                patch.object(web_delivery, "tg_send_doc", new=AsyncMock()) as doc:
            await bot_delivery.deliver_config_to_user(bot, 1, "plan", self.urls, order_id=12, db=self.db)
            await web_delivery.deliver_config_to_user_web(1, "plan", self.urls, order_id=12, db=self.db)
        self.assertEqual([c.args[1].filename for c in bot.send_document.await_args_list], [])
        self.assertEqual([c.args[3] for c in doc.await_args_list], [])
        self.provider.get_config_zip.assert_not_awaited()

    async def test_admin_bot_button_changes_telegram_attachments(self):
        from handlers_admin import create_admin_router
        router = create_admin_router(self.db)
        toggle = next(h.callback for h in router.callback_query.handlers
                      if h.callback.__name__ == "cb_admin_panel_server_flag")
        for on in (False, True, False):
            call = MagicMock(data=f"adm_panel_server_flag:zip:{self.panel}", answer=AsyncMock())
            call.from_user.id = 1
            call.message.edit_text = AsyncMock()
            await toggle(call)
            bot = MagicMock(send_message=AsyncMock(), send_document=AsyncMock())
            await bot_delivery._send_vpn_files(bot, 1, self.owner, self.db)
            self.assertEqual([c.args[1].filename for c in bot.send_document.await_args_list],
                             ["buyer-configs.zip"] if on else [])
            self.assertIs((await admin.api_panel_server_advanced(self.panel, admin={"id": 1}))["wui_send_zip"], on)

    async def test_single_and_grouped_zip_with_and_without_order(self):
        with self.db._get_conn() as conn:
            conn.execute('UPDATE custom_configs SET order_id=12 WHERE id=?', (self.cid,))
        self.assertFalse(delivery_extras.delivery_file_targets(self.db, 12, self.urls, 2))
        for enabled in (1, 0):
            self.db.update_panel_server(self.panel, wui_send_zip=enabled)
            for links in ([self.owner], self.urls[:1], self.urls):
                for order in (None, 12):
                    bot = MagicMock(token='123:test', send_message=AsyncMock(), send_photo=AsyncMock(), send_document=AsyncMock())
                    with patch.object(bot_delivery, 'notify_delivered_subscription', new=AsyncMock()), \
                            patch.object(bot_delivery, 'prepare_delivery', new=AsyncMock(return_value=('ok', []))), \
                            patch.object(web_delivery, 'prepare_delivery', new=AsyncMock(return_value=('ok', []))), \
                            patch.object(bot_delivery, 'prepare_group_delivery', new=AsyncMock(return_value=('ok', []))), \
                            patch.object(web_delivery, 'prepare_group_delivery', new=AsyncMock(return_value=('ok', []))), \
                            patch.object(bot_delivery, 'qr_bytes_with_fallback', new=AsyncMock(return_value=b'qr')), \
                            patch.object(web_delivery, 'qr_bytes_with_fallback', new=AsyncMock(return_value=b'qr')), \
                            patch.object(web_delivery, 'tg_send', new=AsyncMock(return_value=True)), \
                            patch.object(web_delivery, 'tg_send_photo', new=AsyncMock(return_value=True)) as photo, \
                            patch.object(web_delivery, 'tg_send_doc', new=AsyncMock()) as doc:
                        await bot_delivery.deliver_config_to_user(bot, 1, 'plan', links, order_id=order, db=self.db)
                        await web_delivery.deliver_config_to_user_web(1, 'plan', links, order_id=order, db=self.db)
                    expected = ['buyer-configs.zip'] if enabled else []
                    self.assertEqual([c.args[1].filename for c in bot.send_document.await_args_list], expected)
                    self.assertEqual([c.args[3] for c in doc.await_args_list], expected)
                    self.assertEqual(bot.send_photo.await_count, len(links))
                    self.assertEqual(photo.await_count, len(links))
        self.provider.get_config_files.assert_not_awaited()

    async def test_active_service_numbered_links_refresh_offline_and_overflow(self):
        import handlers_user as hu
        from types import SimpleNamespace
        with self.db._get_conn() as conn:
            conn.execute('UPDATE custom_configs SET user_limit=2 WHERE id=?', (self.cid,))
        router = hu.create_user_router(self.db)
        callbacks = {h.callback.__name__: h.callback for h in router.callback_query.handlers}
        call = MagicMock(data=f'mo_view:x{self.cid}', answer=AsyncMock())
        call.from_user.id = 1
        call.message.edit_text = AsyncMock()
        call.message.answer = AsyncMock()
        urls = [url + '/new' for url in self.urls]
        def result(values):
            return SimpleNamespace(subscription_url=self.owner, raw={'user_subscriptions': [
                {'subscription_url': url} for url in values]})
        provider = MagicMock(get_user_usage=AsyncMock(side_effect=TimeoutError()))
        provider.get_user = AsyncMock(side_effect=[result(urls), TimeoutError(), result([u + 'x'*125 for u in [f'https://p.invalid/{i}/' for i in range(50)]])])
        with patch.object(hu, 'get_provider', return_value=provider), patch.object(hu, 'fetch_sub_info', new=AsyncMock(return_value=None)):
            for name in ('cb_my_orders_view', 'cb_my_orders_refresh'):
                await callbacks[name](call)
                text = call.message.edit_text.await_args.args[0]
                for n, url in enumerate(urls, 1):
                    self.assertIn(f'کاربر {n}:\n`{url}`', text)
                self.assertNotIn(self.owner, text)
            await callbacks['cb_my_orders_view'](call)
            chunks = [c.args[0] for c in call.message.answer.await_args_list]
            self.assertGreater(len(chunks), 1)
            self.assertTrue(all(len(s) <= 3800 for s in chunks))
            self.assertEqual(''.join(chunks).count('<code>'), 50)

    async def test_off_keeps_delivery_text_links_and_qr_without_documents(self):
        self.off()
        self.db.set_setting("delivery_message_template_wui", "CUSTOM {subscription_link}" + "\n" + bot_delivery._FILE_NOTICE)
        with self.db._get_conn() as conn:
            conn.execute("UPDATE custom_configs SET order_id=12 WHERE id=?", (self.cid,))

        async def info(link, name=""):
            return {"is_sub": True, "sub_url": link, "configs": [], "protocol": None,
                    "name": None, "volume": None, "duration": None}

        for links in ([self.owner], self.urls[:1], self.urls):
            bot = MagicMock(token="123:test", send_message=AsyncMock(), send_photo=AsyncMock(), send_document=AsyncMock())
            with patch.object(bot_delivery, "collect_service_info", new=info), \
                    patch.object(bot_delivery, "panel_sub_info", new=AsyncMock(return_value=None)), \
                    patch.object(bot_delivery, "notify_delivered_subscription", new=AsyncMock()), \
                    patch.object(bot_delivery, "qr_bytes_with_fallback", new=AsyncMock(return_value=b"qr")), \
                    patch.object(web_delivery, "qr_bytes_with_fallback", new=AsyncMock(return_value=b"qr")), \
                    patch.object(web_delivery, "tg_send", new=AsyncMock(return_value=True)) as msg, \
                    patch.object(web_delivery, "tg_send_photo", new=AsyncMock(return_value=True)) as photo, \
                    patch.object(web_delivery, "tg_send_doc", new=AsyncMock()) as doc:
                await bot_delivery.deliver_config_to_user(bot, 1, "plan", links, order_id=12, db=self.db)
                await web_delivery.deliver_config_to_user_web(1, "plan", links, order_id=12, db=self.db)
            bot.send_document.assert_not_awaited()
            expected = len(links)
            self.assertEqual(bot.send_photo.await_count, expected)
            doc.assert_not_awaited()
            self.assertEqual(photo.await_count, expected)
            # For a single link, the delivery text is the QR caption. For a group,
            # Telegram receives a combined message followed by labelled QR photos.
            bot_texts = [c.args[1] for c in bot.send_message.await_args_list]
            bot_texts += [c.kwargs.get("caption", "") for c in bot.send_photo.await_args_list]
            web_texts = [c.args[2] for c in msg.await_args_list]
            web_texts += [c.args[4] if len(c.args) > 4 else "" for c in photo.await_args_list]
            for texts in (bot_texts, web_texts):
                text = "\n".join(texts)
                self.assertIn("CUSTOM", text)
                for link in links:
                    self.assertIn(link, text)
                self.assertNotIn("📎", text)
        self.provider.get_config_zip.assert_not_awaited()
        self.provider.get_config_files.assert_not_awaited()
        self.assertNotIn(bot_delivery._FILE_NOTICE, bot_delivery.default_delivery_template("wui"))
        self.assertIn(bot_delivery._FILE_NOTICE, bot_delivery.default_delivery_template("doctordns"))

    async def test_no_loose_files_on_invalid_archive_or_attached_nodes(self):
        with patch("dedicated_sub.wg_files_for_config", return_value=[
                {"filename": "node.conf", "profile": base.WG}]) as wg:
            self.provider.get_config_zip.return_value = b"PK broken"
            self.assertEqual(await self.names(), [])
            self.provider.get_config_files.assert_not_awaited()
            self.off()
            self.assertEqual(await self.names(), [])
            wg.assert_not_called()
            self.provider.get_config_zip.assert_awaited_once()
            # A different panel still delivers its own node file.
            other = self.db.add_panel_server("M", "marzban", "https://m.invalid", "u", "p")
            self.db.add_custom_config(1, other, "m", 1, 30, "https://m.invalid/other")
            docs = await delivery_extras.collect_vpn_files(self.db, "https://m.invalid/other")
            self.assertEqual([d["filename"] for d in docs], ["node.conf"])

    async def test_global_vpn_files_off_overrides_panel_zip(self):
        self.db.set_setting("deliver_vpn_files_enabled", "0")
        self.assertEqual(await self.names(), [])
        self.provider.get_config_zip.assert_not_awaited()
