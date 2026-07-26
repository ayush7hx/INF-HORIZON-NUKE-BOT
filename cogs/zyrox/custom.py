import discord
from discord.ext import commands


class _custom(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    """Custom commands"""

    def help_custom(self):
        emoji = '<:zmodule:1504087758585593898>'
        label = "7hx Custom Commands"
        description = "Show you the custom commands added for 7hx"
        return emoji, label, description

    @commands.group()
    async def __Custom__(self, ctx: commands.Context):
        """`getadmin`, `massdm`, `senddm`, `massban`"""
        pass
