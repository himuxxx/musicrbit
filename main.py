#!/usr/bin/env python3
"""
Shakib Music Bot - Telegram VC Music Bot (notun kore banano)
=============================================================
Group / Channel-e add korle admin dile, shudhu OWNER_ID theke
jekono direct link play kora jabe.

Ki kore:
  - Bot-ke group/channel-e add koro + admin dao (Manage Voice Chats)
  - Assistant (user account) nije theke VC-te join kore gaan bajabe
  - Owner group-e giye bolbe:  /play <direct link / YouTube link / gaan-er nam>
  - Ba owner shudhu link-ta pathaleo cholbe (command chara)
  - /pause /resume /skip /stop /queue /joinvc /leavevc /volume

Base: GitHub - TheHamkerCat/Telegram_VC_Bot + hazindu/HasiiMusicBot
      (Pyrogram + PyTgCalls 2.2, yt-dlp)
License: MIT (base repo-gulor moto open-source)

Config: .env file-e dao, token/chat-e dio na -
  API_ID, API_HASH, BOT_TOKEN, STRING_SESSION, OWNER_ID
"""

import asyncio
import json
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("music_bot")

# ---------------------------------------------------------------- config
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "")
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
STRING_SESSION = os.getenv("STRING_SESSION", "")
OWNER_IDS = set()
for _x in (os.getenv("OWNER_ID", "") or "").split(","):
    _x = _x.strip()
    if _x.lstrip("-").isdigit():
        OWNER_IDS.add(int(_x))

MISSING = []
if not API_ID:
    MISSING.append("API_ID")
if not API_HASH:
    MISSING.append("API_HASH")
if not BOT_TOKEN:
    MISSING.append("BOT_TOKEN")
if not STRING_SESSION:
    MISSING.append("STRING_SESSION")
if not OWNER_IDS:
    MISSING.append("OWNER_ID")
if MISSING:
    print("❌ .env-e egulo missing: " + ", ".join(MISSING))
    print("   .env.sample copy kore .env baniye value bosao, tarpor abar chalao.")
    print("   Token / session string kokhono chat-e dio na.")
    sys.exit(1)

AUDIO_EXTS = (".mp3", ".m4a", ".ogg", ".opus", ".wav", ".flac", ".aac", ".mp4", ".mkv", ".webm")
URL_RE = re.compile(r"https?://\S+")

# ---------------------------------------------------------------- imports (config-er pore, jate missing config agei dhora pore)
from pyrogram import Client, filters  # noqa: E402  (pyroblack theke ashe, import name pyrogram)
from pyrogram.enums import ParseMode  # noqa: E402
from pyrogram.types import Message  # noqa: E402
from pytgcalls import PyTgCalls, types  # noqa: E402

# Pyrogram Client loop dhore rakhe, tai Client bananor agei ekta loop set
# korte hobe ar seshe sei loop-ei chalate hobe. asyncio.run() notun loop
# banay bole "attached to a different loop" error ashe.
loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)

bot = Client("music_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)
assistant = Client(
    "music_assistant",
    api_id=API_ID,
    api_hash=API_HASH,
    session_string=STRING_SESSION,
)
calls = PyTgCalls(assistant, cache_duration=100)


@dataclass
class Track:
    title: str
    url: str  # direct audio URL ba local file path
    source: str = "direct"  # direct | youtube | search | reply
    requested_by: str = ""
    is_video: bool = False


# chat_id -> {"queue": [Track], "current": Track|None, "playing": bool}
STATE: dict[int, dict] = {}


def get_state(chat_id: int) -> dict:
    return STATE.setdefault(chat_id, {"queue": [], "current": None, "playing": False, "loop": False, "notify_chat": None})


def is_owner(user_id: int | None) -> bool:
    return user_id is not None and user_id in OWNER_IDS


def owner_only_msg(msg: Message) -> bool:
    """Owner na hole False + reply dey. Owner hole True."""
    if is_owner(msg.from_user.id if msg.from_user else None):
        return True
    return False


# ---------------------------------------------------------------- yt-dlp resolve
def _resolve_sync(query: str, video: bool = False) -> tuple[str, str, bool]:
    """yt-dlp diye link/search theke direct audio/video URL ber koro.
    Returns: (title, stream_url, is_video)
    Video hole 480p-er upore neoa hoy na — source 720p/1080p/4K holeo
    yt-dlp 480p variant-ta anbe, tai Render free-te CPU kom lagbe.
    Direct mp4/m3u8 hole yt-dlp lage na, sorasori URL jay."""
    # NOTE: function-ta thread-e chole, tai ekhane video flag-ta lagbe
    import yt_dlp

    query = query.strip()
    is_url = query.startswith("http://") or query.startswith("https://")
    # Direct audio file hole yt-dlp lagbe na - sorasori stream koro
    low = query.lower().split("?")[0]
    if is_url and low.endswith(AUDIO_EXTS):
        title = low.rsplit("/", 1)[-1] or "Direct audio"
        return title, query, False
    # m3u8 (HLS) holeo sorasori stream koro - ffmpeg HLS bujhe.
    # yt-dlp diye ghurale variant bodle jay, tai direct-i valo.
    # Age ei path-e yt-dlp cholto, ekhon direct.
    from urllib.parse import unquote

    decoded = unquote(query.lower())
    if is_url and ".m3u8" in decoded:
        # Proxy link-e asol .m3u8 query-r vitore thake, tai decoded-e khujo.
        title = decoded.rsplit("/", 1)[-1].split("?")[0] or "HLS stream"
        # Proxy-wrapped link-e variant selection koro na — yt-dlp direct
        # variant URL dile proxy-r header/token haray, ffmpeg segment pai na.
        path_only = query.lower().split("?")[0]
        if video and path_only.endswith(".m3u8"):
            # Master playlist theke 480p variant nao — na hole ffmpeg sobcheye
            # boro variant decode kore Render free CPU-te lag kore.
            try:
                opts = {
                    "format": "best[height<=360]/best[height<=480]/best",
                    "noplaylist": True,
                    "quiet": True,
                    "no_warnings": True,
                }
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(query, download=False)
                    variant_url = info.get("url") or ""
                    if variant_url:
                        log.info("HLS variant: height=%s format=%s", info.get("height"), info.get("format_id"))
                        return info.get("title") or title, variant_url, True
            except Exception:
                pass
        return title, query, False

    # Video hole 480p-er beshi neio na, audio hole best audio nao
    fmt = "bestvideo[height<=360]+bestaudio/best[height<=360]/best[height<=480]/best" if video else "bestaudio/best"
    opts = {
        "format": fmt,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "extract_flat": False,
        "default_search": "ytsearch1",
    }
    # YouTube majhe majhe bot-check chay ("Sign in to confirm you're not a bot").
    # cookies.txt thakle yt-dlp oita use korbe — YouTube theke export kore
    # cookies.txt file-ta bot-er folder-e rakhlei hobe.
    cookiefile = _cookies_file()
    if cookiefile:
        opts["cookiefile"] = cookiefile
    # YouTube majhe majhe ek client-e player response dey na — onno client try koro.
    info = None
    last_err: Exception | None = None
    for client in (None, "tv", "android", "ios"):
        for fmt_try in (fmt, "best"):
            try:
                attempt = dict(opts)
                attempt["format"] = fmt_try
                if client:
                    attempt["extractor_args"] = {"youtube": {"player_client": [client]}}
                with yt_dlp.YoutubeDL(attempt) as ydl:
                    info = ydl.extract_info(query, download=False)
                break
            except Exception as e:
                last_err = e
                info = None
        if info is not None:
            break
    if info is None:
        raise last_err or ValueError("Link theke info pawa jay nai: " + query)
    if True:
        # search hole entries theke prothom-ta nao
        if "entries" in info and info["entries"]:
            info = info["entries"][0]
        title = info.get("title") or query
        stream_url = info.get("url") or ""
        if video:
            # Video hole audio-only format cholbe na — video+audio lagbe.
            # info["url"] na thakle 480p-er kachakachi combined format nao.
            if not stream_url and info.get("formats"):
                cands = [f for f in info["formats"] if f.get("vcodec") != "none" and f.get("acodec") != "none" and f.get("url")]
                cands.sort(key=lambda f: abs((f.get("height") or 480) - 480))
                if cands:
                    stream_url = cands[0]["url"]
            if not stream_url:
                raise ValueError("Video URL pawa jay nai: " + query)
            return title, stream_url, True
        audio_url = stream_url
        # YouTube hole format theke audio-only URL nao
        if not audio_url and info.get("formats"):
            for fmt in reversed(info["formats"]):
                if fmt.get("acodec") != "none" and fmt.get("vcodec") == "none":
                    audio_url = fmt.get("url")
                    break
            if not audio_url:
                audio_url = info["formats"][-1].get("url", "")
        if not audio_url:
            raise ValueError("Audio URL pawa jay nai: " + query)
        return title, audio_url, False


async def resolve_track(query: str, requested_by: str, video: bool = False) -> Track:
    title, url, _is_video = await asyncio.to_thread(_resolve_sync, query, video)
    source = "direct" if query.startswith("http") else "search"
    if "youtube.com" in query or "youtu.be" in query:
        source = "youtube"
    if ".m3u8" in query.lower():
        source = "m3u8"
    # /playvideo dile video hisebe bajao, /play dile audio-only
    return Track(title=title, url=url, source=source, requested_by=requested_by, is_video=video)


def _fetch_m3u_sync(m3u_url: str) -> list[str]:
    """m3u playlist file download kore vitore thaka http link-gulo ber koro.
    yt-dlp m3u playlist thikmoto handle kore na, tai nije parse kora hoy."""
    import urllib.request

    req = urllib.request.Request(m3u_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        text = resp.read().decode("utf-8", errors="ignore")
    urls: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("http://") or line.startswith("https://"):
            if line not in urls:
                urls.append(line)
    return urls


def _is_youtube_playlist(query: str) -> bool:
    q = query.lower()
    if "youtube.com" not in q and "youtu.be" not in q:
        return False
    # watch?v=...&list=... hole single video hisebe bajao, playlist na.
    if "watch?v=" in q or "youtu.be/" in q:
        return False
    return "list=" in q or "/playlist" in q


def _cookies_file() -> str | None:
    """Render env-e YOUTUBE_COOKIES_B64 thakle cookies.txt baniye path dao."""
    if Path("cookies.txt").exists():
        return "cookies.txt"
    raw = os.getenv("YOUTUBE_COOKIES_B64", "")
    if raw:
        try:
            import base64

            Path("cookies.txt").write_bytes(base64.b64decode(raw))
            return "cookies.txt"
        except Exception:
            return None
    return None


def _fetch_playlist_sync(query: str) -> list[str]:
    """YouTube playlist theke prothom 10 ta video link ber koro.
    Full extraction-e Render theke 403 ashe, tai flat + tv client use hoy."""
    import yt_dlp

    opts = {
        "extract_flat": True,
        "playlistend": 10,
        "quiet": True,
        "no_warnings": True,
        "extractor_args": {"youtube": {"player_client": ["tv", "android", "web"]}},
    }
    cookiefile = _cookies_file()
    if cookiefile:
        opts["cookiefile"] = cookiefile
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(query, download=False)
    urls: list[str] = []
    for entry in (info.get("entries") or []):
        if not entry:
            continue
        vid = entry.get("id")
        url = entry.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
        if url and url not in urls:
            urls.append(url)
    return urls


async def resolve_playlist_tracks(query: str, requested_by: str, video: bool = False) -> list[Track]:
    urls = await asyncio.to_thread(_fetch_playlist_sync, query)
    tracks: list[Track] = []
    for u in urls:
        try:
            tracks.append(await resolve_track(u, requested_by, video=video))
        except Exception as e:
            log.warning("Playlist vitore link skip (%s): %s", u, e)
    return tracks


async def resolve_m3u_tracks(m3u_url: str, requested_by: str, video: bool = False) -> list[Track]:
    urls = await asyncio.to_thread(_fetch_m3u_sync, m3u_url)
    tracks: list[Track] = []
    for u in urls:
        low = u.lower().split("?")[0]
        if low.endswith(AUDIO_EXTS) or low.endswith(".m3u8"):
            title = low.rsplit("/", 1)[-1] or u
            tracks.append(Track(title=title, url=u, source="m3u", requested_by=requested_by, is_video=video))
        else:
            try:
                tracks.append(await resolve_track(u, requested_by, video=video))
            except Exception as e:
                log.warning("m3u vitore link skip (%s): %s", u, e)
    return tracks


# ---------------------------------------------------------------- playback
async def ensure_assistant_in_chat(chat_id: int, channel: bool = False) -> bool:
    """Assistant VC-te join korte parle chat-e thakte hobe.
    Channel hole sudhu admin holei stream korte parbe."""
    try:
        member = await assistant.get_chat_member(chat_id, "me")
        status = str(getattr(member.status, "value", member.status)).lower().rsplit(".", 1)[-1]
        if channel:
            return status in ("administrator", "owner", "creator")
        if status in ("member", "administrator", "owner", "creator"):
            return True
    except Exception:
        pass
    if channel:
        return False
    # Bot admin hole invite link diye assistant-ke dhukao
    try:
        link = await bot.export_chat_invite_link(chat_id)
        await assistant.join_chat(link)
        return True
    except Exception as e:
        log.warning("Assistant-ke chat-e dhukano jay nai (%s): %s", chat_id, e)
        return False


def _probe_sync(url: str) -> tuple[bool, bool]:
    """ffprobe diye dekho link-e audio/video stream ache kina.
    Returns: (has_audio, has_video). Link khula na gele ValueError."""
    cmd = ["ffprobe", "-v", "error", "-show_streams", "-of", "json"]
    if url.startswith("http://") or url.startswith("https://"):
        cmd += ["-user_agent", "Mozilla/5.0"]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
    if out.returncode != 0:
        detail = (out.stderr or "").strip().splitlines()
        raise ValueError(detail[-1] if detail else "ffprobe fail")
    data = json.loads(out.stdout or "{}")
    kinds = {s.get("codec_type") for s in data.get("streams", [])}
    return ("audio" in kinds, "video" in kinds)


async def play_track(chat_id: int, track: Track):
    # Bajche bolar age link-ta sotti khule kina check koro,
    # na hole false Bajche diye stream chupchap bondho hoye jay.
    try:
        has_audio, has_video = await asyncio.to_thread(_probe_sync, track.url)
    except Exception as e:
        log.warning("Probe fail (%s): %s", track.title, e)
        raise ValueError(f"Link theke stream pawa jay nai: {e}")
    log.info("Probe ok: %s audio=%s video=%s", track.title, has_audio, has_video)
    if track.is_video and not has_video:
        raise ValueError("Ei link-e video stream nai, audio-only link mone hocche.")
    if not has_audio and not has_video:
        raise ValueError("Ei link-e audio/video kono stream-i pawa jay nai.")
    st = get_state(chat_id)
    st["current"] = track
    st["playing"] = True
    # Video hole 480p, 20fps — Render free (0.5 CPU) e 720p lag korbe, tai 480p.
    # Audio hole video IGNORE (agekar moto).
    if track.is_video:
        stream = types.MediaStream(
            media_path=track.url,
            audio_parameters=types.AudioQuality.MEDIUM,
            audio_flags=types.MediaStream.Flags.REQUIRED,
            video_flags=types.MediaStream.Flags.REQUIRED,
            video_parameters=types.raw.VideoParameters(width=640, height=360, frame_rate=15),
            ffmpeg_parameters="-probesize 10M -analyzeduration 5M",
        )
    else:
        stream = types.MediaStream(
            media_path=track.url,
            audio_parameters=types.AudioQuality.STUDIO,
            audio_flags=types.MediaStream.Flags.REQUIRED,
            video_flags=types.MediaStream.Flags.IGNORE,
            ffmpeg_parameters="-probesize 10M -analyzeduration 5M -fflags +genpts+igndts",
        )
    # Age theke VC-te thakle ghost stream clear koro (Hasii pattern)
    try:
        await calls.leave_call(chat_id, close=False)
        await asyncio.sleep(0.3)
    except Exception:
        pass
    for attempt in range(3):
        try:
            await calls.play(
                chat_id=chat_id,
                stream=stream,
                config=types.GroupCallConfig(auto_start=True),
            )
            log.info("Stream start: chat=%s title=%s video=%s", chat_id, track.title, track.is_video)
            return
        except Exception as e:
            msg = str(e)
            if "GROUPCALL" in msg or "NoActiveGroupCall" in type(e).__name__:
                if attempt < 2:
                    await asyncio.sleep(1)
                    continue
            raise


async def play_next(chat_id: int):
    st = get_state(chat_id)
    notify = st.get("notify_chat") or chat_id
    if not st["queue"]:
        # 24/7 loop on thakle same track abar bajao, VC theke berio na
        if st.get("loop") and st.get("current"):
            try:
                await play_track(chat_id, st["current"])
                return
            except Exception as e:
                log.warning("Loop replay fail (%s): %s", chat_id, e)
        st["current"] = None
        st["playing"] = False
        try:
            await calls.leave_call(chat_id, close=False)
        except Exception:
            pass
        try:
            await bot.send_message(notify, "⏹ Queue sesh — VC theke beriye gelam.", parse_mode=ParseMode.DISABLED)
        except Exception:
            pass
        return
    nxt = st["queue"].pop(0)
    try:
        await play_track(chat_id, nxt)
        await bot.send_message(notify, f"▶️ Bajche: {nxt.title}\n@{nxt.requested_by}", parse_mode=ParseMode.DISABLED)
    except Exception as e:
        log.warning("Next track play fail (%s): %s", chat_id, e)
        await bot.send_message(notify, f"❌ Bajate parlam na: {nxt.title}\n{e}", parse_mode=ParseMode.DISABLED)
        await play_next(chat_id)


@calls.on_update()
async def _on_update(_, update: types.Update):
    try:
        if isinstance(update, types.StreamEnded):
            log.info("StreamEnded: chat=%s type=%s", update.chat_id, update.stream_type)
            if update.stream_type == types.StreamEnded.Type.AUDIO:
                asyncio.create_task(play_next(update.chat_id))
        elif isinstance(update, types.ChatUpdate):
            if update.status in (
                types.ChatUpdate.Status.KICKED,
                types.ChatUpdate.Status.LEFT_GROUP,
                types.ChatUpdate.Status.CLOSED_VOICE_CHAT,
            ):
                st = get_state(update.chat_id)
                st["queue"].clear()
                st["current"] = None
                st["playing"] = False
    except Exception as e:
        log.debug("update handler: %s", e)


# ---------------------------------------------------------------- helpers
HELP_TEXT = """🎵 **Music Bot — sudhu owner chalate parbe**

Bot-ke group/channel-e add koro + **admin** dao (Manage Voice Chats).
Tarpor group-e VC start koro (na korleo auto-start hobe).

**Owner command (group-e):**
/play <direct link / YouTube link / gaan-er nam> — audio
/playvideo <direct link> — video (480p, 20fps)
  - direct mp3 link: `/play https://example.com/song.mp3`
  - video: `/playvideo https://example.com/video.mp4`
  - m3u8 (HLS/live): `/play https://example.com/live.m3u8` ya `/playvideo` diye
  - m3u playlist: `/play https://example.com/list.m3u` (vitore sob gaan queue hobe)
  - YouTube: `/play https://youtu.be/xxxx`
  - search: `/play arohi gaan`
  - audio/video file-te reply diye `/play` — oi file bajbe
  - sudhu link pathaleo bajbe (command chara)
/pause — thambe
/resume — abar cholbe
/skip — porer gaan
/stop ya /end — bondho + queue clear
/queue — queue dekho
/loop — 24/7 loop on/off (sesh hole same gaan/video abar bajbe)
/joinvc — assistant-ke VC-te ano
/leavevc — assistant VC theke ber hobe
/volume 1-200 — volume
/help — ei list
/id — tomar ID + chat ID (OWNER_ID ber korte)

**Private-e:** /start, /help, /id
⚠️ Regular bot VC-te join korte pare na — tai STRING_SESSION-er
user account (assistant) gaan bajay. Assistant account-keo
group-e thakte hobe (na thakle bot nije invite link diye dhukabe).
"""

START_TEXT = """👋 Ami Music Bot.
Group/channel-e add kore admin dao, tarpor owner `/play <link>` dile ami VC-te gaan bajabo.

Sahajjo lagle /help dao. Tomar ID jante /id dao."""


async def reply(msg: Message, text: str):
    try:
        await msg.reply_text(text)
    except Exception:
        # Markdown entity-te gondogol hole (ENTITY_BOUNDS_INVALID)
        # plain text hisebe pathao, jate reply-ta ontoto jay.
        try:
            await msg.reply_text(text, parse_mode=ParseMode.DISABLED)
        except Exception:
            await bot.send_message(msg.chat.id, text, parse_mode=ParseMode.DISABLED)


async def need_owner(msg: Message) -> bool:
    # Admin (OWNER_ID) chara karo command-e bot sara dibe na.
    return is_owner(msg.from_user.id if msg.from_user else None)


def _enum_text(value) -> str:
    # Pyrogram 3-e chat.type / member.status string na, Enum.
    # Enum hole tar value nao, na hole string hisebe nao.
    return str(getattr(value, "value", value)).lower().rsplit(".", 1)[-1]


async def need_group(msg: Message) -> bool:
    if _enum_text(msg.chat.type) in ("group", "supergroup", "channel"):
        return True
    await reply(msg, "ℹ️ Gaan bajate group/channel-e giye command dao — private-e bajbe na.\nGroup-e: /play link")
    return False


_target_cache: dict[int, int] = {}


async def stream_target(msg: Message) -> int:
    """Group-er linked channel thakle channel live stream-e bajao,
    na hole group VC-tei bajao."""
    gid = msg.chat.id
    if gid in _target_cache:
        return _target_cache[gid]
    target = gid
    try:
        full = await bot.get_chat(gid)
        linked = getattr(full, "linked_chat", None)
        if linked is not None and _enum_text(linked.type) == "channel":
            target = linked.id
    except Exception:
        pass
    _target_cache[gid] = target
    return target


# ---------------------------------------------------------------- handlers
@bot.on_message(filters.command("start") & filters.private)
async def cmd_start(_, msg: Message):
    if not is_owner(msg.from_user.id if msg.from_user else None):
        return
    await reply(msg, START_TEXT)


@bot.on_message(filters.command("id"))
async def cmd_id(_, msg: Message):
    if not is_owner(msg.from_user.id if msg.from_user else None):
        return
    uid = msg.from_user.id if msg.from_user else 0
    await reply(msg, f"👤 Tomar ID: `{uid}`\n💬 Chat ID: `{msg.chat.id}`\n\nOWNER_ID-e tomar ID-ta bosao.")


@bot.on_message(filters.command("help"))
async def cmd_help(_, msg: Message):
    if not is_owner(msg.from_user.id if msg.from_user else None):
        return
    await reply(msg, HELP_TEXT)


@bot.on_message(filters.command(["play", "playvideo"]) & filters.group)
async def cmd_play(_, msg: Message):
    if not await need_owner(msg):
        return
    if not await need_group(msg):
        return
    chat_id = await stream_target(msg)
    is_channel = chat_id != msg.chat.id
    get_state(chat_id)["notify_chat"] = msg.chat.id
    ensure_fail = ("❌ Assistant-ke channel admin dao (Manage Voice Chats shoho), tarpor abar try koro." if is_channel else "❌ Assistant-ke group-e dhukate parlam na. Assistant account-ke nije group-e add koro, tarpor abar try koro.")
    who = (msg.from_user.username or str(msg.from_user.id)) if msg.from_user else "?"
    is_video_cmd = (msg.text or "").strip().startswith("/playvideo")

    # Reply-to-audio hole oi file bajao
    r = msg.reply_to_message
    if r and (r.audio or r.voice or r.video or r.document):
        await reply(msg, "⬇️ File download hocche...")
        try:
            path = await r.download()
        except Exception as e:
            await reply(msg, f"❌ Download fail: `{e}`")
            return
        track = Track(title=(r.audio.title if r.audio and r.audio.title else Path(path).name),
                      url=str(path), source="reply", requested_by=who,
                      is_video=is_video_cmd or bool(r.video))
        st = get_state(chat_id)
        if st["playing"] and st["current"]:
            st["queue"].append(track)
            await reply(msg, f"➕ Queue-e add holo: **{track.title}** (#{len(st['queue'])})")
        else:
            await reply(msg, f"▶️ Bajche: **{track.title}**")
            await play_track(chat_id, track)
        return

    parts = msg.text.split(None, 1) if msg.text else []
    if len(parts) < 2:
        await reply(msg, "ℹ️ Use: `/play <link>` (audio) ya `/playvideo <link>` (video, 480p)\nJemon: `/play https://example.com/song.mp3`")
        return
    query = parts[1].strip()
    await reply(msg, "🔍 Link khujchi...")
    # .m3u playlist hole vitore sob link queue hobe
    if query.lower().split("?")[0].endswith(".m3u"):
        try:
            tracks = await resolve_m3u_tracks(query, who, video=is_video_cmd)
        except Exception as e:
            await reply(msg, f"❌ m3u playlist khulte parlam na.\n`{e}`")
            return
        if not tracks:
            await reply(msg, "❌ m3u file-er vitore kono playable link pailam na.")
            return
        if not await ensure_assistant_in_chat(chat_id, channel=is_channel):
            await reply(msg, ensure_fail)
            return
        st = get_state(chat_id)
        if st["playing"] and st["current"]:
            st["queue"].extend(tracks)
            await reply(msg, f"➕ m3u theke {len(tracks)} ta gaan queue-e add holo.")
            return
        first = tracks.pop(0)
        st["queue"].extend(tracks)
        try:
            await play_track(chat_id, first)
            await reply(msg, f"▶️ Bajche: **{first.title}**\n📋 m3u theke aro {len(tracks)} ta queue-e ache.")
        except Exception as e:
            await reply(msg, f"❌ VC-te bajate parlam na.\n`{e}`")
        return
    # YouTube playlist hole prothom 10 ta gaan queue hobe
    if _is_youtube_playlist(query):
        try:
            tracks = await resolve_playlist_tracks(query, who, video=is_video_cmd)
        except Exception as e:
            await reply(msg, f"❌ Playlist khulte parlam na.\n`{e}`")
            return
        if not tracks:
            await reply(msg, "❌ Playlist-e kono playable gaan pailam na.")
            return
        if not await ensure_assistant_in_chat(chat_id, channel=is_channel):
            await reply(msg, ensure_fail)
            return
        st = get_state(chat_id)
        if st["playing"] and st["current"]:
            st["queue"].extend(tracks)
            await reply(msg, f"➕ Playlist theke {len(tracks)} ta gaan queue-e add holo.")
            return
        first = tracks.pop(0)
        st["queue"].extend(tracks)
        try:
            await play_track(chat_id, first)
            await reply(msg, f"▶️ Bajche: **{first.title}**\n📋 Playlist theke aro {len(tracks)} ta queue-e ache.")
        except Exception as e:
            await reply(msg, f"❌ VC-te bajate parlam na.\n`{e}`")
        return
    try:
        track = await resolve_track(query, who, video=is_video_cmd)
    except Exception as e:
        await reply(msg, f"❌ Link theke gaan ber korte parlam na.\n`{e}`")
        return
    if not await ensure_assistant_in_chat(chat_id, channel=is_channel):
        await reply(msg, ensure_fail)
        return
    st = get_state(chat_id)
    if st["playing"] and st["current"]:
        st["queue"].append(track)
        await reply(msg, f"➕ Queue-e add holo: **{track.title}** (#{len(st['queue'])})")
        return
    try:
        await play_track(chat_id, track)
        await reply(msg, f"▶️ Bajche: **{track.title}**")
    except Exception as e:
        await reply(msg, f"❌ VC-te bajate parlam na — group-e VC start ache to? Bot + assistant admin to?\n`{e}`")


@bot.on_message(filters.group & filters.text & ~filters.command(["start", "help", "id", "play", "playvideo", "pause", "resume", "skip", "stop", "end", "queue", "loop", "joinvc", "leavevc", "volume"]))
async def plain_link_play(_, msg: Message):
    """Owner sudhu link pathaleo bajbe — ager bot-er moto."""
    if not msg.text or not msg.from_user:
        return
    text = msg.text.strip()
    if not URL_RE.fullmatch(text):
        return
    if not is_owner(msg.from_user.id):
        return
    # /play hisebe chalao
    msg.text = f"/play {text}"
    await cmd_play(_, msg)


@bot.on_message(filters.command("pause") & filters.group)
async def cmd_pause(_, msg: Message):
    if not await need_owner(msg):
        return
    target = await stream_target(msg)
    try:
        await calls.pause(target)
        get_state(target)["playing"] = False
        await reply(msg, "⏸ Pause kora holo.")
    except Exception as e:
        await reply(msg, f"❌ Pause hoy nai: `{e}`")


@bot.on_message(filters.command("resume") & filters.group)
async def cmd_resume(_, msg: Message):
    if not await need_owner(msg):
        return
    target = await stream_target(msg)
    try:
        await calls.resume(target)
        get_state(target)["playing"] = True
        await reply(msg, "▶️ Abar cholche.")
    except Exception as e:
        await reply(msg, f"❌ Resume hoy nai: `{e}`")


@bot.on_message(filters.command(["skip", "next"]) & filters.group)
async def cmd_skip(_, msg: Message):
    if not await need_owner(msg):
        return
    await reply(msg, "⏭ Skip korchi...")
    await play_next(await stream_target(msg))


@bot.on_message(filters.command(["stop", "end"]) & filters.group)
async def cmd_stop(_, msg: Message):
    if not await need_owner(msg):
        return
    target = await stream_target(msg)
    st = get_state(target)
    st["queue"].clear()
    st["current"] = None
    st["playing"] = False
    try:
        await calls.leave_call(target, close=False)
    except Exception:
        pass
    await reply(msg, "⏹ Bondho kora holo, queue clear.")


@bot.on_message(filters.command("queue") & filters.group)
async def cmd_queue(_, msg: Message):
    st = get_state(await stream_target(msg))
    lines = []
    if st["current"]:
        lines.append(f"▶️ Bajche: **{st['current'].title}**")
    if st["queue"]:
        for i, t in enumerate(st["queue"], 1):
            lines.append(f"{i}. {t.title}")
    await reply(msg, "\n".join(lines) if lines else "📭 Queue khali.")


@bot.on_message(filters.command("loop") & filters.group)
async def cmd_loop(_, msg: Message):
    if not await need_owner(msg):
        return
    st = get_state(await stream_target(msg))
    st["loop"] = not st.get("loop", False)
    await reply(msg, f"🔁 Loop {'ON — sesh hole same-ta abar bajbe (24/7).' if st['loop'] else 'OFF.'}")


@bot.on_message(filters.command("joinvc") & filters.group)
async def cmd_joinvc(_, msg: Message):
    if not await need_owner(msg):
        return
    target = await stream_target(msg)
    if await ensure_assistant_in_chat(target, channel=(target != msg.chat.id)):
        await reply(msg, "✅ Assistant ache. /play dile VC-te join kore bajabe.")
    elif target != msg.chat.id:
        await reply(msg, "❌ Assistant-ke channel admin dao (Manage Voice Chats shoho).")
    else:
        await reply(msg, "❌ Assistant-ke group-e dhukate parlam na — nije add koro.")


@bot.on_message(filters.command("leavevc") & filters.group)
async def cmd_leavevc(_, msg: Message):
    if not await need_owner(msg):
        return
    target = await stream_target(msg)
    try:
        await calls.leave_call(target, close=False)
    except Exception:
        pass
    get_state(target)["playing"] = False
    await reply(msg, "👋 Assistant VC theke beriye gelo.")


@bot.on_message(filters.command("volume") & filters.group)
async def cmd_volume(_, msg: Message):
    if not await need_owner(msg):
        return
    parts = msg.text.split(None, 1) if msg.text else []
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await reply(msg, "ℹ️ Use: `/volume 100` (1-200)")
        return
    vol = max(1, min(200, int(parts[1].strip())))
    try:
        await calls.change_volume_call(await stream_target(msg), vol)
        await reply(msg, f"🔊 Volume: {vol}")
    except Exception as e:
        await reply(msg, f"❌ Volume change hoy nai: `{e}`")


# ---------------------------------------------------------------- Render keep-alive
# Render free web service 15 min idle thakle ghumay. Cronjob (cron-job.org)
# proti 10 min-e Render link-e hit dile service jege thake.
# Tai choto ekta HTTP server chalano hoy — / ar /health-e OK dey.
# Bot Background Worker hisebe chalaleo ei server kono khoti kore na.
async def _health_server():
    try:
        from aiohttp import web

        async def _ok(_req):
            return web.Response(text="Music bot running")

        app = web.Application()
        app.router.add_get("/", _ok)
        app.router.add_get("/health", _ok)
        port = int(os.getenv("PORT", "10000") or 10000)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", port)
        await site.start()
        log.info("Health server cholche: port %s (Render cronjob ping-er jonno)", port)
    except Exception as e:
        log.warning("Health server start hoy nai: %s", e)


# ---------------------------------------------------------------- main
async def main():
    log.info("Bot start hocche... OWNER_ID=%s", sorted(OWNER_IDS))
    asyncio.create_task(_health_server())
    await bot.start()
    await assistant.start()
    me = await bot.get_me()
    ub = await assistant.get_me()
    log.info("Bot: @%s | Assistant: @%s (%s)", me.username, ub.username, ub.id)
    await calls.start()
    log.info("PyTgCalls start holo. Bot cholche — Ctrl+C diye bondho koro.")
    await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        loop.run_until_complete(main())
    except KeyboardInterrupt:
        print("\nBondho kora holo.")
