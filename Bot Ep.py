#!/usr/bin/env python3
"""
KDrama Hub / Pamir K-Mix — Single-Episode Multi-Quality Bot
Features:
  - Cover Photo + Single Episode upload with MULTIPLE Qualities (480p, 720p, 1080p, custom)
  - Existing Pamir K-Mix stylish title & branding system
  - Existing Firebase Realtime Database (dramax-40eb6) under isolated `epbot_*` nodes
  - PER-EPISODE shortlink verification (LinkSnip Supabase + standard API fallback)
  - Interactive Post Builder (/post): send Photo + Title -> choose options -> add unlimited Link Buttons
    with clear on-screen link format examples (same-row `|` or new-row lines)
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import random
import re
import string
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.error import RetryAfter, TelegramError
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ---------------- LOGGING ----------------
logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("epbot")

# ---------------- CONFIG ----------------
BOT_TOKEN = os.getenv(
    "BOT_TOKEN",
    "9036556021:AAHvsONSwOtQdiFgVkP43mHxFcC_gV7z0yg",
)

# Existing Firebase Realtime Database (isolated under epbot_* nodes)
FIREBASE_DB_URL = "https://dramax-40eb6-default-rtdb.asia-southeast1.firebasedatabase.app"

# Existing LinkSnip Supabase DB
LINKSNIP_SUPABASE_URL = "https://lqwbjeasvzqovfkwfkip.supabase.co"
LINKSNIP_SUPABASE_KEY = "sb_publishable_shhaRYjWrzX0wHzppmZHmQ_yPPbesez"

# Owner & Admin Config
OWNER_USERNAMES = {"pamirkumar"}  # lowercase without @
OWNER_IDS: set[int] = set()

# Default Branding (matches existing bot)
DEFAULT_USERNAME = "@Kdramabypamir"
DEFAULT_POWERED_BY = "Pamir K-Mix"
DEFAULT_POST_CHANNEL = "@Kdramabypamir"
DEFAULT_AUTO_DELETE_MINUTES = 10  # 0 to disable

QUALITY_PATTERN = re.compile(r"\b(2160p|1440p|1080p|720p|540p|480p|360p|4K|HD|FHD|WEB-DL)\b", re.IGNORECASE)

# In-memory wizard states (per admin user_id)
ep_wizard: dict[int, dict] = {}
post_wizard: dict[int, dict] = {}

# ---------------- STYLISH TITLE SYSTEM ----------------
_STYLISH_UPPER = {
    "A": "𝗔", "B": "𝗕", "C": "𝗖", "D": "𝗗", "E": "𝗘", "F": "𝗙", "G": "𝗚",
    "H": "𝗛", "I": "𝗜", "J": "𝗝", "K": "𝗞", "L": "𝗟", "M": "𝗠", "N": "𝗡",
    "O": "𝗢", "P": "𝗣", "Q": "𝗤", "R": "𝗥", "S": "𝗦", "T": "𝗧", "U": "𝗨",
    "V": "𝗩", "W": "𝗪", "X": "𝗫", "Y": "𝗬", "Z": "𝗭",
}
_STYLISH_LOWER = {
    "a": "𝗮", "b": "𝗯", "c": "𝗰", "d": "𝗱", "e": "𝗲", "f": "𝗳", "g": "𝗴",
    "h": "𝗵", "i": "𝗶", "j": "𝗷", "k": "𝗸", "l": "𝗹", "m": "𝗺", "n": "𝗻",
    "o": "𝗼", "p": "𝗽", "q": "𝗾", "r": "𝗿", "s": "𝘀", "t": "𝘁", "u": "𝘂",
    "v": "𝘃", "w": "𝘄", "x": "𝘅", "y": "𝘆", "z": "𝘇",
}
_STYLISH_DIGITS = {
    "0": "𝟬", "1": "𝟭", "2": "𝟮", "3": "𝟯", "4": "𝟰",
    "5": "𝟱", "6": "𝟲", "7": "𝟳", "8": "𝟴", "9": "𝟵",
}


def to_stylish(text: str) -> str:
    out = []
    for ch in text:
        if ch in _STYLISH_UPPER:
            out.append(_STYLISH_UPPER[ch])
        elif ch in _STYLISH_LOWER:
            out.append(_STYLISH_LOWER[ch])
        elif ch in _STYLISH_DIGITS:
            out.append(_STYLISH_DIGITS[ch])
        else:
            out.append(ch)
    return "".join(out)


def gen_code(length: int = 8) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(random.choices(alphabet, k=length))


def detect_quality(text: str) -> Optional[str]:
    if not text:
        return None
    m = QUALITY_PATTERN.search(text)
    if not m:
        return None
    val = m.group(1)
    if val.lower() in ("4k", "hd", "fhd", "web-dl"):
        return val.upper()
    return val.lower()


def build_ep_caption(title: str, qualities: list[dict], extra_note: str = "") -> str:
    q_labels = " | ".join(q["label"] for q in qualities) if qualities else "—"
    lines = [
        f"🎬 <b>{html.escape(to_stylish(title))}</b>",
        "",
        f"🎞 <b>Qualities:</b> {html.escape(q_labels)}",
        f"⚡ <b>Powered by:</b> {html.escape(DEFAULT_POWERED_BY)}",
        f"📢 <b>Channel:</b> {html.escape(DEFAULT_USERNAME)}",
    ]
    if extra_note:
        lines.extend(["", extra_note])
    return "\n".join(lines)


def build_file_caption(title: str, quality_label: str, size_mb: Optional[float] = None) -> str:
    lines = [
        f"🎬 <b>{html.escape(to_stylish(title))}</b>",
        f"📺 <b>Quality:</b> {html.escape(quality_label)}",
    ]
    if size_mb and size_mb > 0:
        lines.append(f"📦 <b>Size:</b> {size_mb:.1f} MB")
    lines.extend([
        f"⚡ <b>Powered by:</b> {html.escape(DEFAULT_POWERED_BY)}",
        f"📢 <b>Join:</b> {html.escape(DEFAULT_USERNAME)}",
    ])
    return "\n".join(lines)


# ---------------- FIREBASE HELPERS ----------------
def _fb_request(method: str, path: str, payload=None):
    url = f"{FIREBASE_DB_URL}/{path.lstrip('/')}.json"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        body = resp.read().decode("utf-8")
        return json.loads(body) if body else None


async def fb_get(path: str):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _fb_request, "GET", path, None)


async def fb_put(path: str, payload):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _fb_request, "PUT", path, payload)


async def fb_delete(path: str):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _fb_request, "DELETE", path, None)


async def fb_save_episode(code: str, record: dict) -> None:
    await fb_put(f"epbot_episodes/{code}", record)


async def fb_get_episode(code: str) -> Optional[dict]:
    res = await fb_get(f"epbot_episodes/{code}")
    return res if isinstance(res, dict) else None


async def fb_list_episodes() -> dict:
    res = await fb_get("epbot_episodes")
    return res if isinstance(res, dict) else {}


async def fb_delete_episode(code: str) -> None:
    await fb_delete(f"epbot_episodes/{code}")


async def fb_increment_click(code: str) -> None:
    try:
        cur = await fb_get(f"epbot_episodes/{code}/clicks")
        new_val = (int(cur) if isinstance(cur, (int, float)) else 0) + 1
        await fb_put(f"epbot_episodes/{code}/clicks", new_val)
    except Exception:
        pass


async def fb_get_autodelete() -> int:
    try:
        res = await fb_get("epbot_settings/auto_delete_minutes")
        if isinstance(res, int):
            return res
    except Exception:
        pass
    return DEFAULT_AUTO_DELETE_MINUTES


async def fb_set_autodelete(minutes: int) -> None:
    await fb_put("epbot_settings/auto_delete_minutes", minutes)


async def fb_get_post_channel() -> str:
    try:
        res = await fb_get("epbot_settings/post_channel")
        if isinstance(res, str) and res.strip():
            return res.strip()
    except Exception:
        pass
    return DEFAULT_POST_CHANNEL


async def fb_set_post_channel(ch: str) -> None:
    await fb_put("epbot_settings/post_channel", ch.strip())


async def fb_get_verify_config() -> dict:
    """
    Reads epbot_settings/verify. If shortener_api is empty, falls back to existing bot's
    bot_settings/verify shortener_api so the user doesn't have to re-configure it.
    """
    cfg = {"enabled": True, "shortener_api": ""}
    try:
        res = await fb_get("epbot_settings/verify")
        if isinstance(res, dict):
            cfg.update(res)
    except Exception:
        pass
    if not cfg.get("shortener_api"):
        try:
            old_cfg = await fb_get("bot_settings/verify")
            if isinstance(old_cfg, dict) and old_cfg.get("shortener_api"):
                cfg["shortener_api"] = old_cfg["shortener_api"]
        except Exception:
            pass
    return cfg


async def fb_set_verify_config(cfg: dict) -> None:
    await fb_put("epbot_settings/verify", cfg)


# PER-EPISODE verification storage: epbot_verified/{user_id}/{ep_code}
async def fb_is_ep_verified(user_id: int, ep_code: str) -> bool:
    try:
        res = await fb_get(f"epbot_verified/{user_id}/{ep_code}")
        return bool(isinstance(res, dict) and res.get("verified"))
    except Exception:
        return False


async def fb_mark_ep_verified(user_id: int, ep_code: str) -> None:
    payload = {"verified": True, "at": int(time.time())}
    await fb_put(f"epbot_verified/{user_id}/{ep_code}", payload)


async def fb_save_verify_token(token: str, user_id: int, ep_code: str) -> None:
    payload = {"user_id": user_id, "ep_code": ep_code, "created_at": int(time.time())}
    await fb_put(f"epbot_verify_tokens/{token}", payload)


async def fb_consume_verify_token(token: str) -> Optional[dict]:
    rec = await fb_get(f"epbot_verify_tokens/{token}")
    if isinstance(rec, dict):
        await fb_delete(f"epbot_verify_tokens/{token}")
        return rec
    return None


# ---------------- SHORTENER (LinkSnip Supabase + API fallback) ----------------
def _shorten_sync(api_or_site: str, long_url: str) -> str:
    api_or_site = api_or_site.strip()
    if "{url}" not in api_or_site and "url=" not in api_or_site and "/api" not in api_or_site:
        chars = string.ascii_letters + string.digits
        code = "".join(random.choices(chars, k=5))
        endpoint = f"{LINKSNIP_SUPABASE_URL}/rest/v1/short_links"
        payload = json.dumps({"original_url": long_url, "short_code": code}).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload,
            method="POST",
            headers={
                "apikey": LINKSNIP_SUPABASE_KEY,
                "Authorization": f"Bearer {LINKSNIP_SUPABASE_KEY}",
                "Content-Type": "application/json",
                "Prefer": "return=minimal",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status not in (200, 201, 204):
                raise RuntimeError(f"Supabase HTTP {resp.status}")
        return f"{api_or_site.rstrip('/')}/?link={code}"

    encoded = urllib.parse.quote(long_url, safe="")
    req_url = api_or_site.replace("{url}", encoded) if "{url}" in api_or_site else api_or_site + encoded
    req = urllib.request.Request(req_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8").strip()
    try:
        j = json.loads(raw)
        for key in ("shortenedUrl", "shortUrl", "short_url", "url", "link"):
            if isinstance(j, dict) and j.get(key):
                return str(j[key])
    except Exception:
        pass
    if raw.startswith("http"):
        return raw
    raise ValueError(f"Invalid shortener response: {raw[:100]}")


async def shorten_url(api_or_site: str, long_url: str) -> str:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _shorten_sync, api_or_site, long_url)


# ---------------- AUTH HELPER ----------------
def is_admin(user) -> bool:
    if not user:
        return False
    if user.id in OWNER_IDS:
        return True
    uname = (user.username or "").lower()
    if uname and uname in OWNER_USERNAMES:
        OWNER_IDS.add(user.id)
        return True
    return False


# ---------------- AUTO-DELETE HELPER ----------------
async def schedule_auto_delete(context: ContextTypes.DEFAULT_TYPE, chat_id: int, message_ids: list[int], minutes: int):
    if minutes <= 0 or not message_ids:
        return

    async def _del_later():
        await asyncio.sleep(minutes * 60)
        for mid in message_ids:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                pass

    asyncio.create_task(_del_later())


# ---------------- BUTTON PARSER FOR POST BUILDER ----------------
FORMAT_HELP_TEXT = (
    "🔗 <b>Link Button bhejne ka sahi format:</b>\n\n"
    "• <b>1 Button (ek line):</b>\n"
    "<code>Watch 720p - https://example.com</code>\n\n"
    "• <b>Ek line mein 2 buttons (<code>|</code> lagayein):</b>\n"
    "<code>480p - https://link1.com | 720p - https://link2.com</code>\n\n"
    "• <b>Multiple rows (alag-alag lines):</b>\n"
    "<code>480p - https://link1.com | 720p - https://link2.com\n"
    "1080p - https://link3.com\n"
    "Join Channel - https://t.me/Kdramabypamir</code>\n\n"
    "<i>Tip: Text aur URL ke beech <code> - </code> lagana zaroori hai. "
    "Link <code>https://</code> ya <code>http://</code> se shuru hona chahiye.</i>"
)


def parse_button_rows(raw_text: str) -> tuple[list[list[dict]], list[str]]:
    """
    Parses multi-line button specs into rows of {"text": ..., "url": ...}.
    Returns (valid_rows, errors).
    """
    rows: list[list[dict]] = []
    errors: list[str] = []
    for lineno, line in enumerate(raw_text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        row: list[dict] = []
        parts = [p.strip() for p in line.split("|") if p.strip()]
        for part in parts:
            if " - " in part:
                label, url = part.rsplit(" - ", 1)
            elif "-" in part and "http" in part:
                idx = part.rfind("http")
                label = part[:idx].rstrip(" -:")
                url = part[idx:]
            else:
                errors.append(f"Line {lineno}: '{part}' mein ' - ' nahi mila.")
                continue
            label = label.strip()
            url = url.strip()
            if not label or not (url.startswith("http://") or url.startswith("https://") or url.startswith("tg://")):
                errors.append(f"Line {lineno}: galat label ya URL ('{part}').")
                continue
            row.append({"text": label, "url": url})
        if row:
            rows.append(row)
    return rows, errors


def build_post_menu_keyboard(uid: int) -> InlineKeyboardMarkup:
    wiz = post_wizard.get(uid, {})
    btn_count = sum(len(r) for r in wiz.get("buttons", []))
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Link Button Jodein", callback_data="post_add_btn")],
        [
            InlineKeyboardButton("✏️ Title/Caption Badlein", callback_data="post_edit_cap"),
            InlineKeyboardButton("🗑 Last Button Hatayein", callback_data="post_del_last"),
        ],
        [InlineKeyboardButton(f"👁 Preview Dekhein ({btn_count} buttons)", callback_data="post_preview")],
        [InlineKeyboardButton("🚀 Channel Mein Post Karein", callback_data="post_publish")],
        [InlineKeyboardButton("❌ Cancel", callback_data="post_cancel")],
    ])


def build_ep_upload_keyboard(qualities: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    if qualities:
        rows.append([InlineKeyboardButton(f"✅ Save Episode ({len(qualities)} quality)", callback_data="ep_save")])
    rows.append([InlineKeyboardButton("❌ Cancel", callback_data="ep_cancel")])
    return InlineKeyboardMarkup(rows)


def build_quality_choice_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("360p", callback_data="ep_q_360p"),
            InlineKeyboardButton("480p", callback_data="ep_q_480p"),
            InlineKeyboardButton("720p", callback_data="ep_q_720p"),
        ],
        [
            InlineKeyboardButton("1080p", callback_data="ep_q_1080p"),
            InlineKeyboardButton("4K", callback_data="ep_q_4K"),
            InlineKeyboardButton("HD", callback_data="ep_q_HD"),
        ],
        [InlineKeyboardButton("❌ Skip This File", callback_data="ep_q_skip")],
    ])


# ---------------- PUBLIC: SHOW EPISODE / VERIFY ----------------
async def send_episode_gate(update: Update, context: ContextTypes.DEFAULT_TYPE, ep_code: str):
    user = update.effective_user
    chat_id = update.effective_chat.id
    ep = await fb_get_episode(ep_code)
    if not ep:
        await context.bot.send_message(chat_id, "❌ Yeh episode nahi mila ya delete kar diya gaya hai.")
        return

    title = ep.get("title", "Episode")
    cover_id = ep.get("cover_file_id")
    qualities = ep.get("qualities", [])
    await fb_increment_click(ep_code)

    # Check PER-EPISODE verification
    vcfg = await fb_get_verify_config()
    needs_verify = bool(vcfg.get("enabled") and vcfg.get("shortener_api") and not is_admin(user))
    if needs_verify:
        already = await fb_is_ep_verified(user.id, ep_code)
        if not already:
            token = gen_code(10)
            await fb_save_verify_token(token, user.id, ep_code)
            bot_username = (await context.bot.get_me()).username
            target_url = f"https://t.me/{bot_username}?start=verify_{token}"
            try:
                short_url = await shorten_url(vcfg["shortener_api"], target_url)
            except Exception as e:
                logger.warning("Shortener error: %s", e)
                short_url = target_url

            cap = build_ep_caption(
                title,
                qualities,
                extra_note=(
                    "🔒 <b>Is episode ko unlock karne ke liye chhota sa verification poora karein.</b>\n"
                    "<i>(Har naye episode ke liye alag verification hota hai.)</i>"
                ),
            )
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("🔓 Verify & Unlock Episode", url=short_url)],
                [InlineKeyboardButton("📢 Join Channel", url=f"https://t.me/{DEFAULT_USERNAME.lstrip('@')}")],
            ])
            if cover_id:
                await context.bot.send_photo(chat_id, photo=cover_id, caption=cap, parse_mode=ParseMode.HTML, reply_markup=kb)
            else:
                await context.bot.send_message(chat_id, text=cap, parse_mode=ParseMode.HTML, reply_markup=kb)
            return

    # Verified (or verification disabled / admin) -> show Quality Picker
    if not qualities:
        await context.bot.send_message(chat_id, "⚠️ Is episode mein abhi koi quality file uplabdh nahi hai.")
        return

    q_rows = []
    row = []
    for idx, q in enumerate(qualities):
        label = q.get("label", f"Q{idx+1}")
        size = q.get("size_mb")
        btn_text = f"📥 {label} ({size:.0f}MB)" if size else f"📥 {label}"
        row.append(InlineKeyboardButton(btn_text, callback_data=f"getq:{ep_code}:{idx}"))
        if len(row) == 2:
            q_rows.append(row)
            row = []
    if row:
        q_rows.append(row)
    q_rows.append([InlineKeyboardButton("📢 Join Main Channel", url=f"https://t.me/{DEFAULT_USERNAME.lstrip('@')}")])

    cap = build_ep_caption(title, qualities, extra_note="👇 <b>Apni pasand ki quality chunein:</b>")
    kb = InlineKeyboardMarkup(q_rows)
    if cover_id:
        await context.bot.send_photo(chat_id, photo=cover_id, caption=cap, parse_mode=ParseMode.HTML, reply_markup=kb)
    else:
        await context.bot.send_message(chat_id, text=cap, parse_mode=ParseMode.HTML, reply_markup=kb)


# ---------------- COMMANDS ----------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    args = context.args or []

    # Deep link handling
    if args:
        param = args[0].strip()
        if param.startswith("verify_"):
            token = param[len("verify_"):]
            rec = await fb_consume_verify_token(token)
            if not rec or int(rec.get("user_id", 0)) != user.id:
                await update.message.reply_text("❌ Verification link invalid ya expire ho gaya hai. Dobara episode link kholein.")
                return
            ep_code = rec.get("ep_code", "")
            await fb_mark_ep_verified(user.id, ep_code)
            await update.message.reply_text("✅ <b>Verification successful!</b> Episode unlock ho gaya hai.", parse_mode=ParseMode.HTML)
            await send_episode_gate(update, context, ep_code)
            return

        if param.startswith("ep_"):
            ep_code = param[len("ep_"):]
            await send_episode_gate(update, context, ep_code)
            return

    if not is_admin(user):
        await update.message.reply_text(
            f"🎬 <b>{html.escape(to_stylish('Welcome to Pamir K-Mix Bot'))}</b>\n\n"
            f"Kripya channel ke official episode link se yahan aayein:\n{DEFAULT_USERNAME}",
            parse_mode=ParseMode.HTML,
        )
        return

    vcfg = await fb_get_verify_config()
    v_status = "ON (Per-Episode)" if vcfg.get("enabled") else "OFF"
    short_status = "Set ✅" if vcfg.get("shortener_api") else "Not Set ⚠️"
    ad_min = await fb_get_autodelete()
    ch = await fb_get_post_channel()

    text = (
        f"👋 <b>{html.escape(to_stylish('Admin Control Panel'))}</b>\n\n"
        f"• <b>Verification:</b> {v_status}\n"
        f"• <b>Shortener:</b> {short_status}\n"
        f"• <b>Post Channel:</b> <code>{html.escape(ch)}</code>\n"
        f"• <b>Auto-Delete:</b> {ad_min} min\n\n"
        "<b>Commands:</b>\n"
        "• /newep — 1 Episode (Cover + Multiple Quality) upload karein\n"
        "• /post — Photo + Title + Unlimited Buttons Post Builder\n"
        "• /list — Saved episodes dekhein / delete karein\n"
        "• /verify on|off — Har episode ka verification ON/OFF\n"
        "• /setshortener &lt;url&gt; — LinkSnip / API link set karein\n"
        "• /setchannel &lt;@channel&gt; — Default post channel set karein\n"
        "• /autodelete &lt;min&gt; — Auto-delete timer set karein (0 = OFF)\n"
        "• /cancel — Current step band karein"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎬 New Episode Upload", callback_data="menu_newep"),
            InlineKeyboardButton("📢 Create Post", callback_data="menu_post"),
        ],
        [InlineKeyboardButton("📋 Saved Episodes", callback_data="menu_list")],
    ])
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def cmd_newep(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user):
        return
    uid = update.effective_user.id
    post_wizard.pop(uid, None)
    ep_wizard[uid] = {"step": "cover", "cover_file_id": None, "title": "", "qualities": [], "pending_file": None}
    await update.effective_message.reply_text(
        "🎬 <b>Naya Episode Upload</b>\n\n"
        "Step 1: Is episode ka <b>Cover Photo (Poster)</b> bhejein.\n"
        "<i>(Aap photo ke caption mein direct Title bhi likh sakte hain!)</i>",
        parse_mode=ParseMode.HTML,
    )


async def cmd_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user):
        return
    uid = update.effective_user.id
    ep_wizard.pop(uid, None)
    post_wizard[uid] = {"step": "await_media", "photo_id": None, "caption": "", "buttons": []}
    await update.effective_message.reply_text(
        "📢 <b>Post Builder Shuru</b>\n\n"
        "Step 1: <b>Photo + Title/Caption</b> bhejein.\n"
        "Uske baad main aapse poochunga ki <b>Link Button</b> ya aur kya add karna hai.",
        parse_mode=ParseMode.HTML,
    )


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user):
        return
    uid = update.effective_user.id
    ep_wizard.pop(uid, None)
    post_wizard.pop(uid, None)
    await update.message.reply_text("❎ Current process cancel kar diya gaya hai.")


async def cmd_verify(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user):
        return
    cfg = await fb_get_verify_config()
    if not context.args:
        status = "ON" if cfg.get("enabled") else "OFF"
        await update.message.reply_text(f"Verification abhi <b>{status}</b> hai.\nBadalne ke liye: <code>/verify on</code> ya <code>/verify off</code>", parse_mode=ParseMode.HTML)
        return
    arg = context.args[0].lower()
    if arg in ("on", "1", "true", "enable"):
        cfg["enabled"] = True
        await fb_set_verify_config(cfg)
        await update.message.reply_text("✅ <b>Per-Episode Verification ON</b> kar diya gaya hai.", parse_mode=ParseMode.HTML)
    elif arg in ("off", "0", "false", "disable"):
        cfg["enabled"] = False
        await fb_set_verify_config(cfg)
        await update.message.reply_text("❎ <b>Per-Episode Verification OFF</b> kar diya gaya hai.", parse_mode=ParseMode.HTML)
    else:
        await update.message.reply_text("Use: <code>/verify on</code> ya <code>/verify off</code>", parse_mode=ParseMode.HTML)


async def cmd_setshortener(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user):
        return
    if not context.args:
        cfg = await fb_get_verify_config()
        await update.message.reply_text(
            f"Current shortener: <code>{html.escape(cfg.get('shortener_api') or 'Not Set')}</code>\n"
            "Set karne ke liye: <code>/setshortener https://your-linksnip-site.netlify.app</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    val = " ".join(context.args).strip()
    cfg = await fb_get_verify_config()
    cfg["shortener_api"] = val
    await fb_set_verify_config(cfg)
    await update.message.reply_text(f"✅ Shortener saved: <code>{html.escape(val)}</code>", parse_mode=ParseMode.HTML)


async def cmd_setchannel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user):
        return
    if not context.args:
        ch = await fb_get_post_channel()
        await update.message.reply_text(
            f"Current post channel: <code>{html.escape(ch)}</code>\n"
            "Badalne ke liye: <code>/setchannel @ChannelUsername</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    ch = context.args[0].strip()
    await fb_set_post_channel(ch)
    await update.message.reply_text(f"✅ Default post channel saved: <code>{html.escape(ch)}</code>", parse_mode=ParseMode.HTML)


async def cmd_autodelete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user):
        return
    if not context.args:
        m = await fb_get_autodelete()
        await update.message.reply_text(
            f"Auto-delete timer: <b>{m} minutes</b> (0 = OFF)\nUse: <code>/autodelete 10</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    try:
        m = max(0, int(context.args[0]))
    except ValueError:
        await update.message.reply_text("Kripya number dalein, jaise: <code>/autodelete 10</code>", parse_mode=ParseMode.HTML)
        return
    await fb_set_autodelete(m)
    await update.message.reply_text(f"✅ Auto-delete timer set to <b>{m} minutes</b>.", parse_mode=ParseMode.HTML)


async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user):
        return
    eps = await fb_list_episodes()
    if not eps:
        await update.effective_message.reply_text("📭 Abhi koi episode save nahi hai. /newep se upload karein.")
        return

    bot_username = (await context.bot.get_me()).username
    items = sorted(eps.items(), key=lambda kv: kv[1].get("created_at", 0), reverse=True)[:15]
    lines = ["📋 <b>Recent Saved Episodes:</b>\n"]
    kb_rows = []
    for code, ep in items:
        t = ep.get("title", "Untitled")
        qs = ", ".join(q.get("label", "") for q in ep.get("qualities", []))
        clicks = ep.get("clicks", 0)
        link = f"https://t.me/{bot_username}?start=ep_{code}"
        lines.append(f"• <b>{html.escape(t)}</b> [{html.escape(qs)}] — {clicks} clicks\n  <code>{link}</code>")
        kb_rows.append([InlineKeyboardButton(f"🗑 Delete: {t[:24]}", callback_data=f"del_ep:{code}")])

    await update.effective_message.reply_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(kb_rows),
        disable_web_page_preview=True,
    )


# ---------------- MESSAGE HANDLERS ----------------
async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user):
        return
    uid = user.id
    photo_id = update.message.photo[-1].file_id
    cap = (update.message.caption or "").strip()

    # Post Builder flow
    if uid in post_wizard and post_wizard[uid].get("step") == "await_media":
        post_wizard[uid]["photo_id"] = photo_id
        post_wizard[uid]["caption"] = cap
        if cap:
            post_wizard[uid]["step"] = "menu"
            await update.message.reply_photo(
                photo=photo_id,
                caption=f"{cap}\n\n━━━━━━━━━━\n👇 <b>Ab chunein aapko aur kya add karna hai:</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=build_post_menu_keyboard(uid),
            )
        else:
            post_wizard[uid]["step"] = "await_title"
            await update.message.reply_text(
                "🖼 Photo mil gaya! Ab is post ka <b>Title / Caption</b> bhejein.",
                parse_mode=ParseMode.HTML,
            )
        return

    # New Episode Cover flow (also starts automatically if admin sends photo directly)
    if uid not in ep_wizard or ep_wizard[uid].get("step") == "cover":
        ep_wizard[uid] = {
            "step": "title",
            "cover_file_id": photo_id,
            "title": "",
            "qualities": [],
            "pending_file": None,
        }
        if cap:
            ep_wizard[uid]["title"] = cap
            ep_wizard[uid]["step"] = "files"
            await update.message.reply_text(
                f"✅ Cover aur Title mil gaya!\n\n"
                f"🎬 <b>{html.escape(to_stylish(cap))}</b>\n\n"
                "Step 2: Ab is episode ki <b>video / document files</b> bhejein (ek-ek karke multiple qualities bhej sakte hain).\n"
                "File ke naam/caption mein <code>480p</code>, <code>720p</code>, <code>1080p</code> ho to auto-detect ho jayega.",
                parse_mode=ParseMode.HTML,
                reply_markup=build_ep_upload_keyboard([]),
            )
        else:
            await update.message.reply_text(
                "🖼 Cover mil gaya!\n\nAb is episode ka <b>Title</b> bhejein (jaise: <code>The Melody of Love S01E03</code>).",
                parse_mode=ParseMode.HTML,
            )


async def handle_media_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user):
        return
    uid = user.id
    if uid not in ep_wizard or ep_wizard[uid].get("step") != "files":
        return

    msg = update.message
    doc = msg.document or msg.video
    if not doc:
        return

    file_type = "video" if msg.video else "document"
    file_name = getattr(doc, "file_name", "") or ""
    file_size = (getattr(doc, "file_size", 0) or 0) / (1024 * 1024)
    cap = msg.caption or ""
    detected = detect_quality(file_name) or detect_quality(cap)

    entry = {
        "file_id": doc.file_id,
        "file_type": file_type,
        "chat_id": msg.chat_id,
        "msg_id": msg.message_id,
        "size_mb": round(file_size, 1) if file_size else None,
        "file_name": file_name,
    }

    if detected:
        entry["label"] = detected
        ep_wizard[uid]["qualities"].append(entry)
        qs = ", ".join(q["label"] for q in ep_wizard[uid]["qualities"])
        await msg.reply_text(
            f"✅ Added quality: <b>{html.escape(detected)}</b>\n"
            f"📦 Total qualities: <b>{html.escape(qs)}</b>\n\n"
            "Aur quality bhejni ho to bhejein, ya neeche <b>Save Episode</b> dabayein.",
            parse_mode=ParseMode.HTML,
            reply_markup=build_ep_upload_keyboard(ep_wizard[uid]["qualities"]),
        )
    else:
        ep_wizard[uid]["pending_file"] = entry
        ep_wizard[uid]["step"] = "await_quality"
        await msg.reply_text(
            "🎞 File mil gayi! Iski <b>Quality</b> chunein (ya text mein type karke bhejein, jaise <code>720p HD</code>):",
            parse_mode=ParseMode.HTML,
            reply_markup=build_quality_choice_keyboard(),
        )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user):
        return
    uid = user.id
    text = (update.message.text or "").strip()
    if not text:
        return

    # Post Builder states
    if uid in post_wizard:
        step = post_wizard[uid].get("step")
        if step == "await_title":
            post_wizard[uid]["caption"] = text
            post_wizard[uid]["step"] = "menu"
            await update.message.reply_photo(
                photo=post_wizard[uid]["photo_id"],
                caption=f"{text}\n\n━━━━━━━━━━\n👇 <b>Ab chunein aapko aur kya add karna hai:</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=build_post_menu_keyboard(uid),
            )
            return

        if step == "await_buttons":
            rows, errors = parse_button_rows(text)
            if not rows:
                err_msg = "\n".join(errors) if errors else "Sahi format mein koi button nahi mila."
                await update.message.reply_text(
                    f"⚠️ {html.escape(err_msg)}\n\n{FORMAT_HELP_TEXT}",
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_post_menu_keyboard(uid),
                )
                return
            post_wizard[uid]["buttons"].extend(rows)
            post_wizard[uid]["step"] = "menu"
            added_cnt = sum(len(r) for r in rows)
            total_cnt = sum(len(r) for r in post_wizard[uid]["buttons"])
            note = f"✅ <b>{added_cnt} button</b> add ho gaye! (Total: <b>{total_cnt}</b>)\n"
            if errors:
                note += "\n⚠️ Kuch lines skip huin:\n" + html.escape("\n".join(errors)) + "\n"
            note += "\nAur button add karne hon to phir se <b>Link Button Jodein</b> dabayein, ya <b>Preview / Post</b> karein."
            await update.message.reply_text(
                note,
                parse_mode=ParseMode.HTML,
                reply_markup=build_post_menu_keyboard(uid),
            )
            return

    # New Episode states
    if uid in ep_wizard:
        step = ep_wizard[uid].get("step")
        if step == "title":
            ep_wizard[uid]["title"] = text
            ep_wizard[uid]["step"] = "files"
            await update.message.reply_text(
                f"✅ Title set:\n🎬 <b>{html.escape(to_stylish(text))}</b>\n\n"
                "Ab is episode ki <b>video / document files</b> bhejein (multiple qualities allowed).\n"
                "Sab upload hone par <b>Save Episode</b> dabayein.",
                parse_mode=ParseMode.HTML,
                reply_markup=build_ep_upload_keyboard(ep_wizard[uid]["qualities"]),
            )
            return

        if step == "await_quality":
            pending = ep_wizard[uid].pop("pending_file", None)
            ep_wizard[uid]["step"] = "files"
            if pending:
                pending["label"] = text[:20]
                ep_wizard[uid]["qualities"].append(pending)
                qs = ", ".join(q["label"] for q in ep_wizard[uid]["qualities"])
                await update.message.reply_text(
                    f"✅ Added quality: <b>{html.escape(pending['label'])}</b>\n"
                    f"📦 Total qualities: <b>{html.escape(qs)}</b>\n\n"
                    "Aur quality bhejein ya <b>Save Episode</b> dabayein.",
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_ep_upload_keyboard(ep_wizard[uid]["qualities"]),
                )
            return


# ---------------- CALLBACK HANDLERS ----------------
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user = query.from_user
    data = query.data or ""
    await query.answer()

    # PUBLIC: deliver selected quality
    if data.startswith("getq:"):
        parts = data.split(":")
        if len(parts) != 3:
            return
        ep_code, idx_s = parts[1], parts[2]
        ep = await fb_get_episode(ep_code)
        if not ep:
            await query.message.reply_text("❌ Episode nahi mila.")
            return

        # Re-check per-episode verification before delivering
        vcfg = await fb_get_verify_config()
        if vcfg.get("enabled") and vcfg.get("shortener_api") and not is_admin(user):
            if not await fb_is_ep_verified(user.id, ep_code):
                await send_episode_gate(update, context, ep_code)
                return

        try:
            idx = int(idx_s)
            q = ep["qualities"][idx]
        except Exception:
            await query.message.reply_text("❌ Quality uplabdh nahi hai.")
            return

        cap = build_file_caption(ep.get("title", "Episode"), q.get("label", "HD"), q.get("size_mb"))
        sent_ids: list[int] = []
        try:
            if q.get("file_type") == "video":
                m = await context.bot.send_video(
                    chat_id=user.id,
                    video=q["file_id"],
                    caption=cap,
                    parse_mode=ParseMode.HTML,
                )
            else:
                m = await context.bot.send_document(
                    chat_id=user.id,
                    document=q["file_id"],
                    caption=cap,
                    parse_mode=ParseMode.HTML,
                )
            sent_ids.append(m.message_id)
        except TelegramError as e:
            await query.message.reply_text(f"❌ File bhejne mein error: {e}")
            return

        ad_min = await fb_get_autodelete()
        if ad_min > 0:
            warn = await context.bot.send_message(
                chat_id=user.id,
                text=f"⏳ <b>Dhyaan dein:</b> Yeh file <b>{ad_min} minute</b> mein auto-delete ho jayegi. Kripya save/forward kar lein.",
                parse_mode=ParseMode.HTML,
            )
            sent_ids.append(warn.message_id)
            await schedule_auto_delete(context, user.id, sent_ids, ad_min)
        return

    # ADMIN-ONLY callbacks below
    if not is_admin(user):
        return
    uid = user.id

    if data == "menu_newep":
        await cmd_newep(update, context)
    elif data == "menu_post":
        await cmd_post(update, context)
    elif data == "menu_list":
        await cmd_list(update, context)

    # Episode delete
    elif data.startswith("del_ep:"):
        code = data.split(":", 1)[1]
        await fb_delete_episode(code)
        await query.message.reply_text(f"🗑 Episode <code>{code}</code> delete kar diya gaya hai.", parse_mode=ParseMode.HTML)

    # Episode quality quick buttons
    elif data.startswith("ep_q_"):
        if uid not in ep_wizard:
            return
        pending = ep_wizard[uid].pop("pending_file", None)
        ep_wizard[uid]["step"] = "files"
        label = data[len("ep_q_"):]
        if label == "skip" or not pending:
            await query.message.reply_text("⏭ File skip kar di gayi.", reply_markup=build_ep_upload_keyboard(ep_wizard[uid]["qualities"]))
            return
        pending["label"] = label
        ep_wizard[uid]["qualities"].append(pending)
        qs = ", ".join(q["label"] for q in ep_wizard[uid]["qualities"])
        await query.message.reply_text(
            f"✅ Added quality: <b>{html.escape(label)}</b>\n📦 Total qualities: <b>{html.escape(qs)}</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_ep_upload_keyboard(ep_wizard[uid]["qualities"]),
        )

    elif data == "ep_save":
        wiz = ep_wizard.pop(uid, None)
        if not wiz or not wiz.get("qualities"):
            await query.message.reply_text("⚠️ Pehle kam se kam 1 quality file bhejein.")
            return
        code = gen_code(8)
        record = {
            "code": code,
            "title": wiz["title"],
            "cover_file_id": wiz["cover_file_id"],
            "qualities": wiz["qualities"],
            "created_at": int(time.time()),
            "clicks": 0,
            "powered_by": DEFAULT_POWERED_BY,
            "username": DEFAULT_USERNAME,
        }
        await fb_save_episode(code, record)
        bot_username = (await context.bot.get_me()).username
        deep_link = f"https://t.me/{bot_username}?start=ep_{code}"
        cap = build_ep_caption(
            wiz["title"],
            wiz["qualities"],
            extra_note=f"🔗 <b>Episode Link:</b>\n<code>{deep_link}</code>",
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("📢 Isse Post Banayein", callback_data=f"ep_to_post:{code}")],
            [InlineKeyboardButton("🎬 New Episode", callback_data="menu_newep")],
        ])
        await query.message.reply_photo(
            photo=wiz["cover_file_id"],
            caption=cap,
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    elif data == "ep_cancel":
        ep_wizard.pop(uid, None)
        await query.message.reply_text("❎ Episode upload cancel kar diya gaya.")

    elif data.startswith("ep_to_post:"):
        code = data.split(":", 1)[1]
        ep = await fb_get_episode(code)
        if not ep:
            await query.message.reply_text("❌ Episode nahi mila.")
            return
        bot_username = (await context.bot.get_me()).username
        deep_link = f"https://t.me/{bot_username}?start=ep_{code}"
        qs = " | ".join(q["label"] for q in ep.get("qualities", []))
        cap = (
            f"🎬 <b>{html.escape(to_stylish(ep['title']))}</b>\n"
            f"🎞 Qualities: {html.escape(qs)}\n"
            f"⚡ By: {DEFAULT_POWERED_BY}"
        )
        post_wizard[uid] = {
            "step": "menu",
            "photo_id": ep["cover_file_id"],
            "caption": cap,
            "buttons": [[{"text": "▷ Watch / Download", "url": deep_link}]],
        }
        await query.message.reply_photo(
            photo=ep["cover_file_id"],
            caption=f"{cap}\n\n━━━━━━━━━━\n✅ Watch button pehle se jod diya gaya hai!\nAur buttons add karne hon to chunein:",
            parse_mode=ParseMode.HTML,
            reply_markup=build_post_menu_keyboard(uid),
        )

    # Post Builder callbacks
    elif data == "post_add_btn":
        if uid not in post_wizard:
            await query.message.reply_text("⚠️ Pehle /post se shuru karein.")
            return
        post_wizard[uid]["step"] = "await_buttons"
        await query.message.reply_text(FORMAT_HELP_TEXT, parse_mode=ParseMode.HTML)

    elif data == "post_edit_cap":
        if uid not in post_wizard:
            return
        post_wizard[uid]["step"] = "await_title"
        await query.message.reply_text("✏️ Naya <b>Title / Caption</b> bhejein:", parse_mode=ParseMode.HTML)

    elif data == "post_del_last":
        if uid not in post_wizard:
            return
        btns = post_wizard[uid].get("buttons", [])
        if btns:
            btns.pop()
            await query.message.reply_text("🗑 Last button row hata di gayi.", reply_markup=build_post_menu_keyboard(uid))
        else:
            await query.message.reply_text("ℹ️ Abhi koi button add nahi hai.", reply_markup=build_post_menu_keyboard(uid))

    elif data == "post_preview":
        wiz = post_wizard.get(uid)
        if not wiz or not wiz.get("photo_id"):
            await query.message.reply_text("⚠️ Pehle /post se shuru karein.")
            return
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(b["text"], url=b["url"]) for b in row]
            for row in wiz.get("buttons", [])
        ]) if wiz.get("buttons") else None
        await query.message.reply_photo(
            photo=wiz["photo_id"],
            caption=wiz.get("caption", ""),
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )
        await query.message.reply_text("👆 Yeh aapke post ka live preview hai.", reply_markup=build_post_menu_keyboard(uid))

    elif data == "post_publish":
        wiz = post_wizard.get(uid)
        if not wiz or not wiz.get("photo_id"):
            await query.message.reply_text("⚠️ Pehle /post se shuru karein.")
            return
        ch = await fb_get_post_channel()
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(b["text"], url=b["url"]) for b in row]
            for row in wiz.get("buttons", [])
        ]) if wiz.get("buttons") else None
        try:
            await context.bot.send_photo(
                chat_id=ch,
                photo=wiz["photo_id"],
                caption=wiz.get("caption", ""),
                parse_mode=ParseMode.HTML,
                reply_markup=kb,
            )
            post_wizard.pop(uid, None)
            await query.message.reply_text(f"🚀 Post successfully <code>{html.escape(ch)}</code> mein publish ho gaya!", parse_mode=ParseMode.HTML)
        except TelegramError as e:
            await query.message.reply_text(
                f"❌ Post nahi bheja ja saka: <code>{html.escape(str(e))}</code>\n"
                f"Check karein ki bot <code>{html.escape(ch)}</code> mein Admin hai (Post Messages permission ke saath).",
                parse_mode=ParseMode.HTML,
                reply_markup=build_post_menu_keyboard(uid),
            )

    elif data == "post_cancel":
        post_wizard.pop(uid, None)
        await query.message.reply_text("❎ Post builder cancel kar diya gaya.")


# ---------------- STARTUP ----------------
async def post_init(application):
    cmds = [
        BotCommand("start", "Start / Admin Panel"),
        BotCommand("newep", "Upload 1 Episode (Cover + Qualities)"),
        BotCommand("post", "Photo + Title + Buttons Post Builder"),
        BotCommand("list", "Saved Episodes List"),
        BotCommand("verify", "Per-Episode Verification ON/OFF"),
        BotCommand("setshortener", "Set Shortener / LinkSnip URL"),
        BotCommand("setchannel", "Set Default Post Channel"),
        BotCommand("autodelete", "Set Auto-Delete Minutes"),
        BotCommand("cancel", "Cancel Current Step"),
    ]
    await application.bot.set_my_commands(cmds)
    logger.info("Bot initialized and commands set.")


def start_health_server():
    """Tiny HTTP server so Render Free Web Service detects an open port."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    port = int(os.getenv("PORT", "10000"))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"OK - Drama Ep Bot running")

        def log_message(self, format, *args):
            return

    server = HTTPServer(("0.0.0.0", port), Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    logger.info(f"Health server listening on port {port}")


def main():
    start_health_server()
    app = ApplicationBuilder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("newep", cmd_newep))
    app.add_handler(CommandHandler("post", cmd_post))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("verify", cmd_verify))
    app.add_handler(CommandHandler("setshortener", cmd_setshortener))
    app.add_handler(CommandHandler("setchannel", cmd_setchannel))
    app.add_handler(CommandHandler("autodelete", cmd_autodelete))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.VIDEO | filters.Document.ALL, handle_media_file))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    logger.info("Single-Episode Multi-Quality Bot is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
