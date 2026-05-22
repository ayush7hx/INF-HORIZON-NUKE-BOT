import discord
from discord.ext import commands
import aiosqlite
import aiohttp
import asyncio
import re
import os
from datetime import datetime, timezone
import logging

logger = logging.getLogger('discord')

SCAM_PATTERNS = [
    r'free\s*nitro',
    r'discord\s*nitro\s*free',
    r'claim\s*(your\s*)?(free\s*)?nitro',
    r'steam\s*(free\s*)?gift',
    r'free\s*gift\s*card',
    r'airdrop',
    r'crypto\s*(airdrop|giveaway|earn)',
    r'bitcoin\s*(earn|free|invest)',
    r'forex\s*(trading|invest)',
    r'earn\s*(money|cash|daily)\s*(online|from home|easy)',
    r'make\s*\$?\d+\s*(daily|per day|a day)',
    r'invest\s*(now|today|here)',
    r'withdraw\s*(now|your\s*earnings)',
    r'onlyfans',
    r'18\+\s*(content|server|link)',
    r'nude(s)?\s*(here|link|leaked)',
    r'click\s*(here|this\s*link)\s*(to\s*(claim|get|win))',
    r'you\s*(have\s*)?(won|just\s*won)',
    r'congratulations.*you.*won',
    r'verify\s*your\s*(discord\s*)?account',
    r'your\s*account\s*(has\s*been\s*)?(suspended|banned|flagged)',
    r'cheap\s*(discord\s*)?followers',
    r'buy\s*(discord\s*)?(followers|members|boosts)\s*(cheap|now)',
    r'csgo\s*(skins?\s*)?(free|bet|gambl)',
    r'stake\.com',
    r'(gambl|betting)\s*site\s*(join|click)',
    r'http[s]?://\S*(free.?nitro|nitro.?free|discord.?gift)\S*',
]

SUSPICIOUS_DOMAINS = [
    'bit.ly', 'tinyurl.com', 'goo.gl', 'ow.ly', 'rb.gy', 'cutt.ly',
    'grabify', 'iplogger', 'ipgrabber', 'blasze.com',
    'steamcommunity.ru', 'steamcommuntiy', 'stearncommuntiy',
    'dlscord', 'discorcl', 'dlscorcl', 'disсord',
    'free-nitro', 'freenitr0', 'nitro-free', 'discordnitro',
    'discord-gift', 'discordgifts', 'dicsord', 'discrd',
]

DANGEROUS_EXTENSIONS = ['.exe', '.bat', '.cmd', '.scr', '.vbs', '.ps1', '.msi', '.pif', '.com', '.jar']


class Manager247(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.enabled_guilds = {}
        self.groq_api_key = os.getenv("GROQ_API_KEY")
        asyncio.create_task(self._delayed_init())

    async def _delayed_init(self):
        await self.bot.wait_until_ready()
        await self._init_db()
        await self._load_settings()

    async def _init_db(self):
        async with aiosqlite.connect("db/manager247.db") as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS manager247 (
                    guild_id INTEGER PRIMARY KEY,
                    enabled INTEGER DEFAULT 0,
                    log_channel_id INTEGER DEFAULT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS manager247_knowledge (
                    guild_id INTEGER,
                    type TEXT,
                    content TEXT,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (guild_id, type)
                )
            """)
            await db.commit()

    async def _load_settings(self):
        try:
            async with aiosqlite.connect("db/manager247.db") as db:
                async with db.execute("SELECT guild_id, enabled FROM manager247") as cursor:
                    async for row in cursor:
                        self.enabled_guilds[row[0]] = bool(row[1])
        except Exception as e:
            logger.error(f"[Manager247] Failed to load settings: {e}")

    async def is_enabled(self, guild_id: int) -> bool:
        return self.enabled_guilds.get(guild_id, False)

    async def scan_server(self, guild: discord.Guild) -> str:
        text_channels = [ch.name for ch in guild.text_channels]
        voice_channels = [ch.name for ch in guild.voice_channels]
        roles = [r.name for r in guild.roles if not r.is_default()]
        categories = [cat.name for cat in guild.categories]
        return (
            f"SERVER NAME: {guild.name}\n"
            f"OWNER: {guild.owner}\n"
            f"TOTAL MEMBERS: {guild.member_count}\n"
            f"CREATED ON: {guild.created_at.strftime('%Y-%m-%d')}\n"
            f"BOOST LEVEL: Tier {guild.premium_tier} ({guild.premium_subscription_count} boosts)\n"
            f"\nCATEGORIES: {', '.join(categories[:20]) if categories else 'None'}\n"
            f"\nTEXT CHANNELS ({len(text_channels)}): {', '.join(text_channels[:30])}\n"
            f"\nVOICE CHANNELS ({len(voice_channels)}): {', '.join(voice_channels[:15])}\n"
            f"\nROLES ({len(roles)}): {', '.join(roles[:25])}\n"
        )

    async def get_server_knowledge(self, guild_id: int) -> str:
        try:
            async with aiosqlite.connect("db/manager247.db") as db:
                auto_cur = await db.execute(
                    "SELECT content FROM manager247_knowledge WHERE guild_id = ? AND type = 'auto'", (guild_id,))
                auto = await auto_cur.fetchone()
                manual_cur = await db.execute(
                    "SELECT content FROM manager247_knowledge WHERE guild_id = ? AND type = 'manual'", (guild_id,))
                manual = await manual_cur.fetchone()
            parts = []
            if auto:
                parts.append(auto[0])
            if manual:
                parts.append(f"\nCOMMUNITY INFO (set by owner):\n{manual[0]}")
            return '\n'.join(parts)
        except Exception:
            return ""

    def is_scam_message(self, content: str) -> tuple:
        content_lower = content.lower()
        for pattern in SCAM_PATTERNS:
            match = re.search(pattern, content_lower)
            if match:
                return True, f"Matched scam pattern: `{pattern}`"
        return False, ""

    def has_suspicious_link(self, content: str) -> tuple:
        urls = re.findall(r'https?://\S+', content.lower())
        for url in urls:
            for domain in SUSPICIOUS_DOMAINS:
                if domain in url:
                    return True, url
        return False, ""

    def has_dangerous_file(self, attachments) -> tuple:
        for attachment in attachments:
            name = attachment.filename.lower()
            for ext in DANGEROUS_EXTENSIONS:
                if name.endswith(ext):
                    return True, attachment.filename
        return False, ""

    async def evaluate_with_ai(self, content: str) -> bool:
        if not self.groq_api_key:
            return False
        try:
            url = "https://api.groq.com/openai/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {self.groq_api_key}",
                "Content-Type": "application/json"
            }
            data = {
                "model": "llama-3.3-70b-versatile",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a Discord security AI. Analyze the message and determine if it is a scam, "
                            "phishing attempt, fraud, spam advertisement, NSFW promotion, or otherwise harmful content. "
                            "Reply with only YES (harmful) or NO (safe). Nothing else."
                        )
                    },
                    {
                        "role": "user",
                        "content": f"Analyze: {content[:600]}"
                    }
                ],
                "temperature": 0.1,
                "max_tokens": 5
            }
            async with aiohttp.ClientSession() as session:
                async with session.post(url, headers=headers, json=data, timeout=aiohttp.ClientTimeout(total=8)) as resp:
                    if resp.status == 200:
                        json_resp = await resp.json()
                        answer = json_resp['choices'][0]['message']['content'].strip().upper()
                        return answer.startswith('YES')
        except Exception:
            pass
        return False

    async def _send_alert(self, message: discord.Message, reason: str):
        guild = message.guild
        embed = discord.Embed(
            title="🛡️ Manager 247 — Threat Removed",
            color=0xFF0000,
            timestamp=discord.utils.utcnow()
        )
        embed.add_field(
            name="User",
            value=f"{message.author.mention} (`{message.author}` | ID: `{message.author.id}`)",
            inline=False
        )
        embed.add_field(name="Reason", value=reason, inline=False)
        embed.add_field(name="Channel", value=message.channel.mention, inline=False)
        if message.content:
            preview = message.content[:300]
            embed.add_field(name="Message Preview", value=f"```{preview}```", inline=False)
        embed.set_thumbnail(url=message.author.display_avatar.url)
        embed.set_footer(text="Manager 247 — 24/7 AI Security Monitor | Action: Auto-deleted")

        log_channel = None
        try:
            async with aiosqlite.connect("db/manager247.db") as db:
                row = await db.execute("SELECT log_channel_id FROM manager247 WHERE guild_id = ?", (guild.id,))
                result = await row.fetchone()
                if result and result[0]:
                    log_channel = guild.get_channel(result[0])
        except Exception:
            pass

        if not log_channel:
            try:
                async with aiosqlite.connect("db/automod.db") as db:
                    row = await db.execute("SELECT log_channel FROM automod_logging WHERE guild_id = ?", (guild.id,))
                    result = await row.fetchone()
                    if result and result[0]:
                        log_channel = guild.get_channel(result[0])
            except Exception:
                pass

        try:
            if log_channel:
                await log_channel.send(embed=embed)
            else:
                await message.channel.send(embed=embed, delete_after=20)
        except Exception:
            pass

    @commands.command(name="manager247", aliases=["m247", "mgr247"])
    @commands.guild_only()
    @commands.has_permissions(administrator=True)
    async def manager247_cmd(self, ctx, action: str = None, *, extra: str = None):
        """24/7 AI Security Manager for your server."""
        guild_id = ctx.guild.id

        if action and action.lower() == "info":
            if not extra:
                embed = discord.Embed(
                    description=(
                        "<:zcross:1448951756372443296> **Please provide community info.**\n\n"
                        "Example: `>manager247 info This is a gaming community focused on Valorant. "
                        "We have channels for announcements, clips, and off-topic.`"
                    ),
                    color=0xFF0000
                )
                await ctx.send(embed=embed)
                return

            async with aiosqlite.connect("db/manager247.db") as db:
                await db.execute(
                    "INSERT OR REPLACE INTO manager247_knowledge (guild_id, type, content, updated_at) VALUES (?, 'manual', ?, ?)",
                    (guild_id, extra, datetime.now(timezone.utc).isoformat())
                )
                await db.commit()

            embed = discord.Embed(
                title="<:ztick:1504088022642200606> Community Info Saved",
                description=(
                    "The AI security manager now knows about your community and will use this "
                    "information to help users and monitor the server better.\n\n"
                    f"**Saved info:**\n```{extra[:500]}```"
                ),
                color=0xFF0000
            )
            embed.set_footer(text="Use >manager247 info again to update this anytime.")
            await ctx.send(embed=embed)
            return

        if action and action.lower() == "status":
            enabled = await self.is_enabled(guild_id)
            knowledge = await self.get_server_knowledge(guild_id)
            embed = discord.Embed(title=f"Manager 247 — {ctx.guild.name}", color=0xFF0000)
            embed.add_field(
                name="Status",
                value="<:Enable:1448949527846322296> **Active**" if enabled else "<:Disable:1448949515787964417> **Inactive**",
                inline=True
            )
            embed.add_field(
                name="Server Knowledge",
                value="✅ Loaded" if knowledge else "❌ Not loaded",
                inline=True
            )
            embed.set_footer(
                text="Use >manager247 to toggle | >manager247 info <text> to add community context",
                icon_url=self.bot.user.avatar.url
            )
            await ctx.send(embed=embed)
            return

        currently_enabled = await self.is_enabled(guild_id)
        new_state = not currently_enabled

        async with aiosqlite.connect("db/manager247.db") as db:
            await db.execute(
                "INSERT OR REPLACE INTO manager247 (guild_id, enabled, updated_at) VALUES (?, ?, ?)",
                (guild_id, int(new_state), datetime.now(timezone.utc).isoformat())
            )
            await db.commit()
        self.enabled_guilds[guild_id] = new_state

        if new_state:
            scan_text = await self.scan_server(ctx.guild)
            async with aiosqlite.connect("db/manager247.db") as db:
                await db.execute(
                    "INSERT OR REPLACE INTO manager247_knowledge (guild_id, type, content, updated_at) VALUES (?, 'auto', ?, ?)",
                    (guild_id, scan_text, datetime.now(timezone.utc).isoformat())
                )
                await db.commit()

            embed = discord.Embed(
                title="<:ztick:1504088022642200606> Manager 247 — Activated",
                description=(
                    "**24/7 AI Security Manager is now ON.**\n\n"
                    "I have fully scanned and learned your server. From now on I will:\n\n"
                    "🔍 **Monitor all messages** 24/7 — including the server owner\n"
                    "🚫 **Auto-delete** fraud links, scam content & dangerous files\n"
                    "🤖 **AI evaluation** of borderline suspicious content\n"
                    "📋 **Alert logs** sent to your log channel automatically\n"
                    "💡 **Server-aware AI** — I know your channels, roles & structure\n\n"
                    "**Optional:**\n"
                    f"• `>manager247 info <text>` — tell me about your community\n"
                    f"• `>manager247 status` — check current status\n"
                    f"• `>manager247` — disable"
                ),
                color=0xFF0000
            )
            embed.set_footer(
                text=f"Scanned: {ctx.guild.member_count} members | {len(ctx.guild.text_channels)} channels | {len(ctx.guild.roles)} roles",
                icon_url=self.bot.user.avatar.url
            )
        else:
            embed = discord.Embed(
                title="<:Disable:1448949515787964417> Manager 247 — Deactivated",
                description="The 24/7 AI Security Manager has been turned **OFF**.\nUse `>manager247` to re-enable.",
                color=0xFF0000
            )

        await ctx.send(embed=embed)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or message.author.bot:
            return

        guild_id = message.guild.id

        if not await self.is_enabled(guild_id):
            return

        content = message.content or ""
        should_delete = False
        reason = ""

        flagged, match_reason = self.is_scam_message(content)
        if flagged:
            should_delete = True
            reason = f"Scam/Fraud pattern detected — {match_reason}"

        if not should_delete:
            has_sus, url = self.has_suspicious_link(content)
            if has_sus:
                should_delete = True
                reason = f"Suspicious/phishing link detected: `{url[:80]}`"

        if not should_delete and message.attachments:
            has_danger, fname = self.has_dangerous_file(message.attachments)
            if has_danger:
                should_delete = True
                reason = f"Dangerous file attachment: `{fname}`"

        if not should_delete and content and ('http' in content or 'www.' in content) and len(content) > 15:
            try:
                ai_flagged = await asyncio.wait_for(self.evaluate_with_ai(content), timeout=10)
                if ai_flagged:
                    should_delete = True
                    reason = "AI identified potentially harmful or fraudulent content"
            except asyncio.TimeoutError:
                pass

        if should_delete:
            try:
                await message.delete()
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                pass
            await self._send_alert(message, reason)

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        if await self.is_enabled(channel.guild.id):
            await self._refresh_scan(channel.guild)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        if await self.is_enabled(channel.guild.id):
            await self._refresh_scan(channel.guild)

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        if await self.is_enabled(role.guild.id):
            await self._refresh_scan(role.guild)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        if await self.is_enabled(role.guild.id):
            await self._refresh_scan(role.guild)

    async def _refresh_scan(self, guild: discord.Guild):
        try:
            knowledge = await self.scan_server(guild)
            async with aiosqlite.connect("db/manager247.db") as db:
                await db.execute(
                    "INSERT OR REPLACE INTO manager247_knowledge (guild_id, type, content, updated_at) VALUES (?, 'auto', ?, ?)",
                    (guild.id, knowledge, datetime.now(timezone.utc).isoformat())
                )
                await db.commit()
        except Exception as e:
            logger.error(f"[Manager247] Server rescan failed: {e}")


async def setup(bot):
    await bot.add_cog(Manager247(bot))
