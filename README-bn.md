# Shakib Music Bot — notun kore banano

Ager zip-er password mone nai, tai bot-ta abar notun kore banano holo.
GitHub theke help neoa hoise: TheHamkerCat/Telegram_VC_Bot (archived, kintu
basic design) + hazindu/HasiiMusicBot (notun, PyTgCalls 2.2.11 pattern).

## Ki kore
- Bot-ke group / channel-e add korle + admin dile, shudhu **OWNER_ID** theke
  jekono direct link play kora jabe.
- Owner group-e `/play <link>` dile, ba sudhu link pathaleo bajbe.
- Direct mp3 link, YouTube link, gaan-er nam diye search — sob cholbe.
- Audio file-te reply diye `/play` dile oi file bajbe.
- `/pause /resume /skip /stop /queue /joinvc /leavevc /volume /help /id`

## Dorkari kotha (na janle bajbe na)
1. **Regular bot VC-te join korte pare na.** Tai ekta user account
   (assistant) lage — `STRING_SESSION` diye oi account login hoy, sei
   account-i VC-te giye gaan bajay.
2. Bot + assistant — duijonkei group-e thakte hobe, bot-ke **admin**
   dite hobe (Manage Voice Chats permission soho).
3. Channel-er khetre: channel-er linked discussion group-e VC cholbe,
   channel-e sorasori VC hoy na — tai channel + tar linked group — duitatei
   bot-ke add koro.

## Setup — Codespace / PC (Linux)
```bash
# 1. ffmpeg (Codespace rebuild-e devcontainer nije install kore dibe)
sudo apt-get update && sudo apt-get install -y ffmpeg

# 2. dependency
pip install -r requirements.txt
# PyPI slow hole mirror (tomar video bot-er moto):
# pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/ --timeout 100 --retries 10

# 3. config
cp .env.sample .env
# .env khule bosao:
# API_ID / API_HASH = my.telegram.org/apps theke
# BOT_TOKEN = @BotFather theke
# OWNER_ID = tomar Telegram numeric ID — bot start-er AGE @userinfobot-e
# Start diye je number dibe oitai bosao (bot OWNER_ID chara start hobe na,
# tai bot-er /id diye prothombar pawa jabe na; username dile cholbe na)
# STRING_SESSION = niche step-4

# 4. assistant session banano
python3 generate_string_session.py
# phone number dao, Telegram code dao, je string dibe oita .env-er STRING_SESSION-e bosao

# 5. chalao
python3 main.py
```

## Group-e use
1. Bot-ke group-e add koro, admin dao.
2. Assistant account-keo group-e add koro (na thakle bot invite link diye dhukabe).
3. Group-e VC start koro (na korleo `/play` dile auto-start try korbe).
4. Owner pathabe:
```
/play https://example.com/song.mp3
/playvideo https://example.com/video.mp4
/play https://youtu.be/xxxx
/play arohi gaan
```
Sudhu link pathaleo bajbe.

## Video + 24/7 loop
- Audio: `/play <link>` — video chara, sudhu gaan.
- Video: `/playvideo <link>` — 480p, 20fps (Render free-er 0.5 CPU-e 720p lag korbe).
- 24/7: `/loop` on koro — sesh hole same gaan/video abar bajbe, VC theke ber hobe na.
  `/stop` dile loop-o bondho hobe.

## Render free (15 min) + cronjob keep-alive
1. GitHub repo theke Render-e **New > Web Service** banau — `render.yaml`
   auto detect hobe, plan **Free** rakho, env vars (API_ID, API_HASH,
   BOT_TOKEN, STRING_SESSION, OWNER_ID) dashboard-e bosau. OWNER_ID bot
   start-er agei @userinfobot theke numeric ID niye bosate hobe.
2. Deploy hole Render ekta link dibe, jemon `https://music-bot-xxxx.onrender.com`
3. [cron-job.org](https://cron-job.org) e free account khulo:
   - Create cronjob > Title: music-bot ping
   - URL: tomar Render link-ta (https://music-bot-xxxx.onrender.com/health)
   - Schedule: Every 10 minutes
   - Save koro.
   Bot-er vitore `/` ar `/health`-e choto server ache, cronjob hit dile
   Render ghumabe na.
4. Limit mone rakho: free-te mashe 750 instance hour — 24/7 mane ~720 hour,
   tai ekta service hole mashe cholbe, kintu bandwidth 5 GB-er beshi hole
   extra charge hote pare. Video 24/7-e bandwidth beshi khabe, tai
   480p-te chalau.

## m3u8 / m3u
- `.m3u8` (HLS/live) cholbe — sorasori ffmpeg diye stream hobe, yt-dlp diye ghurano hoy na.
- `.m3u` playlist cholbe — file-er vitore jotogulo http link ache, sob queue hobe, ekta sesh hole porerta bajbe.
- Shorto ektai: ffmpeg install thakte hobe (Codespace-e devcontainer nije install kore dibe). Ager video bot-e m3u8 fail hoisilo ffmpeg na thakar karone — ekhane seta devcontainer-e fix kora ache.

## Test report (Muse-er check, 2026-11-25)
- PASS: `python3 -m py_compile main.py` — syntax ok
- PASS: `python3 main.py` config-missing check — .env na thakle missing
  list (API_ID, API_HASH, BOT_TOKEN, STRING_SESSION, OWNER_ID) dekhiye thame
- PASS: direct mp3 link — ffprobe diye check: SoundHelix test mp3,
  format=mp3, duration 372s, stream kora jabe (bot-e yt-dlp lage na)
- FAIL (amar PC theke): YouTube search via yt-dlp — YouTube bot-check
  chay ("Sign in to confirm you're not a bot"). Eta amar datacenter IP-er
  karone, bot-er dosh na. Direct link-e ei problem nai. YouTube lagle
  cookies.txt export kore bot-er folder-e rakhle yt-dlp oita use korbe
  (main.py-te cookiefile support ache).
- PASS: ffmpeg install ache kina check
- NOT live-verified: asol Telegram VC-te gaan baja — eta tomar
  API_ID / BOT_TOKEN / STRING_SESSION chara test kora jabe na.
  Tumi Codespace-e chaliye group-e `/play <link>` diye janio.

## File
- `main.py` — bot (single file)
- `requirements.txt` — pyroblack + py-tgcalls 2.2.11 + yt-dlp + dotenv
- `.env.sample` — config sample (asol .env GitHub-e dio na)
- `generate_string_session.py` — assistant session bananor helper
- `.devcontainer/devcontainer.json` — rebuild-e ffmpeg auto-install
