# -*- coding: utf-8 -*-
"""صفحه‌ی «حمایت از پروژه» داخل پنل مدیریت ربات اصلی (فقط مالک و مدیر کامل)."""

import html

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

import donate
from i18n import get_language


async def render(language: str, force: bool = False):
    info = await donate.status(language, force=force)
    labels = info["labels"]
    lines = [f"<b>{html.escape(info['title'])}</b>", "", html.escape(info["description"]), ""]
    if info["goal"]:
        lines += [
            f"{donate.progress_bar(info['percent'])}  {info['percent']}%",
            f"{labels['raised']}: <b>{info['raised_text']}</b>",
            f"{labels['goal']}: <b>{info['goal_text']}</b>",
        ]
        if info["percent"] >= 100:
            lines.append(labels["done"])
    else:
        lines.append(labels["no_goal"])
    if info["updated"]:
        lines.append(f"{labels['updated']}: {html.escape(info['updated'])}")
    rows = []
    if info["donate_url"]:
        rows.append([InlineKeyboardButton(text=labels["pay"], url=info["donate_url"])])
    else:
        lines += ["", labels["no_link"]]
    markup = InlineKeyboardMarkup(inline_keyboard=rows + [
        [InlineKeyboardButton(text=labels["refresh"], callback_data="adm_donate_refresh")],
        [InlineKeyboardButton(text=_back(language), callback_data="adm_back_panel")],
    ])
    return "\n".join(lines), markup


def _back(language: str) -> str:
    return {"fa": "⬅️ بازگشت", "ru": "⬅️ Назад", "zh": "⬅️ 返回"}.get(language, "⬅️ Back")


def register(router: Router, db, senior_admin_only, deny_mid):

    @router.callback_query(F.data.in_({"adm_donate", "adm_donate_refresh"}))
    async def cb_donate(call: CallbackQuery):
        if not senior_admin_only(call.from_user.id):
            return await deny_mid(call)
        await call.answer()
        force = call.data == "adm_donate_refresh"
        text, markup = await render(get_language(), force=force)
        try:
            await call.message.edit_text(text, reply_markup=markup, parse_mode="HTML")
        except Exception as exc:
            if "message is not modified" not in str(exc).lower():
                await call.message.answer(text, reply_markup=markup, parse_mode="HTML")
