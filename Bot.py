import discord
from discord.ext import commands
from dotenv import load_dotenv
import os
import yt_dlp
import asyncio
import logging

# =============================
# LOGGING SETUP
# =============================
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

# =============================
# LOAD TOKEN FROM .env FILE
# =============================
load_dotenv()
TOKEN = os.getenv("TOKEN")

# =============================
# INTENTS CONFIG
# =============================
intents = discord.Intents.all()
bot = commands.Bot(command_prefix="!", intents=intents)

# =============================
# YTDLP / FFmpeg OPTIONS
# =============================
ytdl_format_options = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
}

ffmpeg_options = {"options": "-vn"}

ytdl = yt_dlp.YoutubeDL(ytdl_format_options)

# =============================
# MUSIC SYSTEM
# =============================
class MusicState:
    def __init__(self):
        self.queue = asyncio.Queue()
        self.current = None
        self.play_next = asyncio.Event()
        self.loop_task = None

    async def player_loop(self, guild, voice_client):
        logging.info(f"🎶 Memulai player loop untuk {guild.name}")
        while True:
            self.play_next.clear()
            try:
                source = await self.queue.get()
            except asyncio.CancelledError:
                logging.warning(f"🔁 Player loop dihentikan di {guild.name}")
                return

            self.current = source
            logging.info(f"▶️ Memutar: {source['title']}")
            voice_client.play(
                discord.FFmpegPCMAudio(source["url"], **ffmpeg_options),
                after=lambda e: self.play_next.set()
            )

            await self.play_next.wait()


music_states = {}

def get_state(guild_id):
    if guild_id not in music_states:
        music_states[guild_id] = MusicState()
    return music_states[guild_id]

# =============================
# HELPER FUNCTION
# =============================
async def ensure_voice(interaction: discord.Interaction):
    """Pastikan user di voice channel dan bot bisa join"""
    user_voice = interaction.user.voice
    if not user_voice or not user_voice.channel:
        await interaction.followup.send("❌ Kamu harus berada di voice channel!", ephemeral=True)
        return None

    voice_channel = user_voice.channel
    vc = interaction.guild.voice_client

    try:
        if vc and vc.is_connected():
            if vc.channel.id != voice_channel.id:
                await vc.move_to(voice_channel)
        else:
            vc = await voice_channel.connect()
    except Exception as e:
        await interaction.followup.send(f"⚠️ Gagal connect ke voice channel: {e}", ephemeral=True)
        logging.error(f"Gagal connect: {e}")
        return None

    return vc

# =============================
# EVENTS / BOT READY
# =============================
@bot.event
async def on_ready():
    print("\033[92m==============================")
    print(f"🤖 Bot Online sebagai {bot.user}")
    print("==============================\033[0m")

    try:
        synced_global = await bot.tree.sync()
        print(f"🌐 Slash Command Global: {len(synced_global)}")
    except Exception as e:
        print(f"⚠️ Gagal sync global: {e}")

    for guild in bot.guilds:
        try:
            synced = await bot.tree.sync(guild=discord.Object(id=guild.id))
            print(f"✅ Sinkron ke {guild.name} ({guild.id}) -> {len(synced)} command")
        except Exception as e:
            print(f"⚠️ Gagal sync di {guild.name}: {e}")

    print("🎵 Core Music Bot Siap Digunakan!\n")

# =============================
# EVENT AUTO SYNC SAAT JOIN SERVER BARU
# =============================
@bot.event
async def on_guild_join(guild):
    try:
        synced = await bot.tree.sync(guild=discord.Object(id=guild.id))
        print(f"🔄 Auto-sync ke server baru: {guild.name} ({guild.id}) -> {len(synced)} command")
    except Exception as e:
        print(f"⚠️ Gagal auto-sync di {guild.name}: {e}")

# =============================
# SLASH COMMANDS
# =============================
@bot.tree.command(name="ping", description="Cek apakah bot merespon")
async def ping(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    await interaction.followup.send("✅ Bot aktif dan siap digunakan!")

@bot.tree.command(name="join", description="Suruh bot masuk voice channel kamu")
async def join(interaction: discord.Interaction):
    try:
        await interaction.response.defer(thinking=True)
        vc = await ensure_voice(interaction)
        if vc:
            await interaction.followup.send(f"✅ Bergabung di **{vc.channel.name}**")
        else:
            await interaction.followup.send("❌ Tidak bisa bergabung ke voice channel.")
    except Exception as e:
        await interaction.followup.send(f"⚠️ Error: {e}")

@bot.tree.command(name="leave", description="Suruh bot keluar dari voice channel")
async def leave(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    vc = interaction.guild.voice_client
    if vc:
        await vc.disconnect()
        await interaction.followup.send("👋 Bot keluar dari voice channel.")
        music_states.pop(interaction.guild.id, None)
    else:
        await interaction.followup.send("❌ Bot tidak sedang di voice channel.", ephemeral=True)

@bot.tree.command(name="play", description="Putar musik dari YouTube (link atau keyword)")
async def play(interaction: discord.Interaction, query: str):
    await interaction.response.defer(thinking=True)
    vc = await ensure_voice(interaction)
    if not vc:
        return

    state = get_state(interaction.guild.id)
    try:
        data = await asyncio.get_event_loop().run_in_executor(None, lambda: ytdl.extract_info(query, download=False))
        if "entries" in data:
            data = data["entries"][0]

        info = {"title": data["title"], "url": data["url"], "webpage_url": data["webpage_url"]}
        await state.queue.put(info)
        await interaction.followup.send(f"🎶 Ditambahkan ke antrean: **{info['title']}**")

        if not state.loop_task or state.loop_task.done():
            state.loop_task = asyncio.create_task(state.player_loop(interaction.guild, vc))
    except Exception as e:
        await interaction.followup.send(f"⚠️ Gagal memutar: {e}")
        logging.error(f"Gagal memutar: {e}")

@bot.tree.command(name="skip", description="Lewati lagu yang sedang diputar")
async def skip(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    vc = interaction.guild.voice_client
    if vc and vc.is_playing():
        vc.stop()
        await interaction.followup.send("⏭️ Lagu dilewati.")
    else:
        await interaction.followup.send("❌ Tidak ada lagu yang sedang diputar.", ephemeral=True)

@bot.tree.command(name="pause", description="Pause lagu saat ini")
async def pause(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    vc = interaction.guild.voice_client
    if vc and vc.is_playing():
        vc.pause()
        await interaction.followup.send("⏸️ Lagu dijeda.")
    else:
        await interaction.followup.send("❌ Tidak ada lagu yang sedang diputar.", ephemeral=True)

@bot.tree.command(name="resume", description="Lanjutkan lagu yang dipause")
async def resume(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    vc = interaction.guild.voice_client
    if vc and vc.is_paused():
        vc.resume()
        await interaction.followup.send("▶️ Lagu dilanjutkan.")
    else:
        await interaction.followup.send("❌ Tidak ada lagu yang dipause.", ephemeral=True)

@bot.tree.command(name="stop", description="Hentikan musik dan kosongkan antrean")
async def stop(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    vc = interaction.guild.voice_client
    state = get_state(interaction.guild.id)

    if vc:
        vc.stop()
        if state.loop_task:
            state.loop_task.cancel()
        state.queue = asyncio.Queue()
        await interaction.followup.send("⛔ Musik dihentikan dan antrean dikosongkan.")
    else:
        await interaction.followup.send("❌ Bot tidak sedang di voice channel.", ephemeral=True)

@bot.tree.command(name="queue", description="Lihat antrean musik")
async def queue(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    state = get_state(interaction.guild.id)
    items = list(state.queue._queue)

    if not items:
        await interaction.followup.send("📭 Antrean kosong.")
        return

    desc = "\n".join(f"{i+1}. {song['title']}" for i, song in enumerate(items))
    await interaction.followup.send(f"🎵 **Antrean saat ini:**\n{desc}")

# =============================
# RUN BOT
# =============================
if not TOKEN:
    print("❌ ERROR: Token tidak ditemukan di file .env")
else:
    bot.run(TOKEN)
