"""
AI Coding Assistant Cog — >aicode command.
Tumhare API keys (OpenAI/Gemini/Groq) use karta hai code edit karne ke liye.
"""

from __future__ import annotations
from discord.ext import commands
from discord import *
import discord
import asyncio
import json
import os
import difflib
import textwrap
from datetime import datetime
from core import Cog, zyrox, Context
from utils.Tools import *
from utils.config import OWNER_IDS
from utils.aicode_provider import AIProvider, SYSTEM_PROMPT

AUTHORIZED_ID = 1255716509443948648

BLOCKED_PATHS = [
    ".env", ".git/", ".agents/", ".local/", "node_modules",
    ".pythonlibs", "__pycache__", ".cache", "attached_assets"
]

MAX_OUTPUT_LINES = 400


def is_authorized():
    async def predicate(ctx):
        return ctx.author.id == AUTHORIZED_ID
    return commands.check(predicate)


def _is_safe_path(path: str) -> bool:
    norm = os.path.normpath(path).replace("\\", "/")
    for blocked in BLOCKED_PATHS:
        if blocked in norm:
            return False
    return True


def _read_file(path: str) -> str:
    """Read file contents, safely."""
    if not _is_safe_path(path):
        return f"[BLOCKED] Cannot access: {path}"
    try:
        full = os.path.join(os.getcwd(), path)
        if not os.path.exists(full):
            return f"[NOT FOUND] {path}"
        with open(full, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception as e:
        return f"[ERROR] {e}"


def _write_file(path: str, content: str) -> str:
    """Write content to file."""
    if not _is_safe_path(path):
        return f"[BLOCKED] Cannot write to: {path}"
    try:
        full = os.path.join(os.getcwd(), path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)
        return f"[OK] Written {len(content)} bytes to {path}"
    except Exception as e:
        return f"[ERROR] {e}"


def _shell_exec(command: str) -> str:
    """Run a shell command and return output."""
    # Safety: block destructive commands
    dangerous = ["rm -rf", "rm -r /", "dd ", "mkfs", "chmod 777", 
                 "sudo", ":(){ :|:& };:", "> /dev/sda"]
    for d in dangerous:
        if d in command.lower():
            return f"[BLOCKED] Dangerous command rejected: {d}"
    
    import subprocess
    try:
        result = subprocess.run(
            command, shell=True, capture_output=True, text=True,
            timeout=30, cwd=os.getcwd()
        )
        out = (result.stdout or "") + (result.stderr or "")
        lines = out.split("\n")
        if len(lines) > MAX_OUTPUT_LINES:
            out = "\n".join(lines[:MAX_OUTPUT_LINES])
            out += f"\n... (truncated {len(lines) - MAX_OUTPUT_LINES} more lines)"
        return out or "[No output]"
    except subprocess.TimeoutExpired:
        return "[TIMEOUT] Command took >30 seconds"
    except Exception as e:
        return f"[ERROR] {e}"


def _get_project_context() -> str:
    """Gather basic project structure info."""
    root = os.getcwd()
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        # Skip blocked dirs
        rel = os.path.relpath(dirpath, root)
        if any(b in rel for b in [".git", "__pycache__", ".local", ".pythonlibs", 
                                   ".cache", ".agents", "node_modules", "attached_assets",
                                   "data/emojis"]):
            continue
        for f in filenames:
            if f.endswith((".pyc", ".pyo", ".bin", ".wasm")):
                continue
            full = os.path.join(rel, f)
            if len(full) > 200:
                continue
            files.append(full)
    
    # Get recent git log
    git_log = ""
    try:
        import subprocess
        result = subprocess.run(
            ["git", "log", "--oneline", "-10"],
            capture_output=True, text=True, timeout=5,
            cwd=root
        )
        git_log = result.stdout or "(no git history)"
    except:
        git_log = "(git not available)"

    context = f"""PROJECT STRUCTURE ({len(files)} files):
{chr(10).join(sorted(files)[:60])}

RECENT GIT LOG:
{git_log}

WORKING DIRECTORY: {root}
"""
    return context


class AICode(Cog, name="aicode"):
    """AI Coding Assistant — AP key use karta hai code edit karne ke liye."""

    def __init__(self, client: zyrox):
        self.client = client
        self.ai = AIProvider()

    @commands.command(name="aicode", aliases=["aicoding", "codingassist", "aihelper"])
    @is_authorized()
    async def aicode(self, ctx: Context, *, prompt: str):
        """
        AI Coding Assistant — kisi bhi code change ke liye use karo.
        API keys: OPENAI_API_KEY, GOOGLE_API_KEY, XAI_API_KEY (Secrets mein set karo)

        Usage: >aicode custom.py mein ek naya command add karo
        Usage: >aicode botlogs.py mein bug fix karo
        Usage: >aicode ye error fix karo [error message]
        """
        if not self.ai.has_any_key():
            embed = discord.Embed(
                title="❌ No AI Provider Available",
                description=(
                    "Koi API key set nahi hai. Replit Secrets mein ye set karo:\n\n"
                    "• `OPENAI_API_KEY` — ChatGPT (recommended)\n"
                    "• `GOOGLE_API_KEY` — Gemini\n"
                    "• `XAI_API_KEY` — Grok\n\n"
                    "Koi ek bhi kaafi hai. Main pehle OpenAI try karunga, "
                    "phir Gemini, phir Groq."
                ),
                color=0xFF0000
            )
            return await ctx.reply(embed=embed, mention_author=False)

        # Step 1: Show initial status
        status = await ctx.reply(
            embed=discord.Embed(
                title="🤖 AI Coding Assistant",
                description=f"**Prompt:** {prompt[:500]}{'...' if len(prompt) > 500 else ''}\n\n⏳ AI se response aa raha hai...\n\n**Models available:** {self.ai.available_providers()}",
                color=0xFF0000
            ), mention_author=False
        )

        try:
            # Step 2: Gather context + send to AI
            project_context = _get_project_context()

            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"""PROJECT CONTEXT:
{project_context}

USER REQUEST: {prompt}

IMPORTANT: 
1. First, use "read" operations to understand the files you need to modify.
2. Then use "write" operations with the COMPLETE updated file content.
3. Finally use "shell" to run validation commands like: python -m py_compile <file>
4. End with a "done" operation showing the summary.

Respond in the JSON format specified in the system prompt."""}
            ]

            response = await self.ai.ask(messages)

            # Step 3: Parse AI response
            try:
                # Clean response - remove markdown code blocks if present
                cleaned = response.strip()
                if cleaned.startswith("```"):
                    cleaned = cleaned.split("\n", 1)[1]
                    if cleaned.endswith("```"):
                        cleaned = cleaned[:-3]
                    cleaned = cleaned.strip()
                
                data = json.loads(cleaned)
            except json.JSONDecodeError:
                # If not JSON, show raw response
                return await status.edit(
                    embed=discord.Embed(
                        title="🤖 AI Response (not JSON)",
                        description=f"```\n{response[:1900]}\n```",
                        color=0xFF0000
                    ).set_footer(text="AI ne structured format mein jawab nahi diya. Dobara try karo.")
                )

            explanation = data.get("explanation", "")
            operations = data.get("operations", [])

            if not operations:
                return await status.edit(
                    embed=discord.Embed(
                        title="🤖 AI Response",
                        description=f"{explanation}\n\n(Koi file operations nahi)",
                        color=0xFF0000
                    )
                )

            # Step 4: Show plan and ask for confirmation
            plan_lines = [f"**Plan:** {explanation[:500]}", "", "**Operations:**"]
            
            for i, op in enumerate(operations[:15], 1):
                op_type = op.get("type", "?")
                path = op.get("path", "")
                desc = op.get("description", "")
                
                icons = {"read": "📖", "write": "✏️", "shell": "💻", "done": "✅"}
                icon = icons.get(op_type, "➡️")
                
                plan_lines.append(f"{i}. {icon} **{op_type.upper()}** {path} — {desc[:80]}")

            if len(operations) > 15:
                plan_lines.append(f"\n... aur {len(operations) - 15} aur operations")

            confirm_msg = await ctx.reply(
                embed=discord.Embed(
                    title="📋 AI Code Change Plan",
                    description="\n".join(plan_lines),
                    color=0xFF0000
                ).set_footer(text="React with ✅ to apply, ❌ to cancel"),
                mention_author=False
            )

            await confirm_msg.add_reaction("✅")
            await confirm_msg.add_reaction("❌")

            def check(reaction, user):
                return (user.id == AUTHORIZED_ID and 
                        reaction.message.id == confirm_msg.id and
                        str(reaction.emoji) in ["✅", "❌"])

            try:
                reaction, user = await self.client.wait_for(
                    "reaction_add", timeout=120.0, check=check
                )
            except asyncio.TimeoutError:
                return await confirm_msg.edit(
                    embed=discord.Embed(
                        description="⏰ Timeout — koi response nahi mila. Dobara command run karo.",
                        color=0xFF0000
                    ).set_footer(text="Confirmation timeout")
                )

            if str(reaction.emoji) == "❌":
                return await confirm_msg.edit(
                    embed=discord.Embed(
                        description="❌ Cancelled — koi change nahi kiya gaya.",
                        color=0xFF0000
                    )
                )

            # Step 5: Execute operations
            await status.edit(
                embed=discord.Embed(
                    title="⚙️ Applying Changes...",
                    description="Operations execute ho rahi hain...",
                    color=0xFF0000
                )
            )

            results = []
            errors = []
            
            for i, op in enumerate(operations):
                op_type = op.get("type", "")
                op_path = op.get("path", "")
                op_content = op.get("content", "")
                op_command = op.get("command", "")
                op_desc = op.get("description", "")

                if op_type == "read":
                    content = _read_file(op_path)
                    results.append(f"📖 {op_path}: {len(content)} chars read")
                    # Send file content back to AI for followup if needed
                    
                elif op_type == "write":
                    # Show diff first
                    full_path = os.path.join(os.getcwd(), op_path)
                    old_content = ""
                    if os.path.exists(full_path):
                        try:
                            with open(full_path, "r") as f:
                                old_content = f.read()
                        except:
                            pass
                    
                    result = _write_file(op_path, op_content)
                    results.append(f"✏️ {result}")
                    
                    if old_content:
                        diff = list(difflib.unified_diff(
                            old_content.splitlines(keepends=True),
                            op_content.splitlines(keepends=True),
                            fromfile=f"a/{op_path}",
                            tofile=f"b/{op_path}"
                        ))
                        if diff:
                            diff_text = "".join(diff[-30:])
                            results.append(f"📊 Diff (last 30 lines):\n```diff\n{diff_text}\n```")
                    
                elif op_type == "shell":
                    output = _shell_exec(op_command)
                    if output:
                        results.append(f"💻 `{op_command}`\n```\n{output[:500]}\n```")
                    else:
                        results.append(f"💻 `{op_command}` → OK")
                        
                elif op_type == "done":
                    results.append(f"✅ {op_desc or 'Done!'}")

                # Update progress every 2 ops
                if (i + 1) % 2 == 0 or i == len(operations) - 1:
                    try:
                        prog = discord.Embed(
                            title="⚙️ Applying Changes...",
                            description=f"Progress: `{i+1}/{len(operations)}`",
                            color=0xFF0000
                        )
                        await status.edit(embed=prog)
                    except:
                        pass

            # Step 6: Final result
            result_text = "\n".join(results[-20:])  # last 20 results
            if len(result_text) > 3900:
                result_text = result_text[:3900] + "..."

            final_embed = discord.Embed(
                title="✅ AI Code Changes Complete",
                description=(
                    f"**Prompt:** {prompt[:300]}{'...' if len(prompt) > 300 else ''}\n\n"
                    f"{result_text}"
                ),
                color=0x00FF00
            )
            final_embed.set_footer(text=f"Requested by {ctx.author}")

            # Run validation if any files were written
            written_files = [op.get("path") for op in operations 
                           if op.get("type") == "write" and op.get("path")]
            
            if written_files:
                valid_results = []
                for f in written_files:
                    if f.endswith(".py"):
                        out = _shell_exec(f"python -m py_compile {f}")
                        if "Error" in out or "SyntaxError" in out or out.strip():
                            valid_results.append(f"⚠️ `{f}`: {out.strip()[:200]}")
                        else:
                            valid_results.append(f"✅ `{f}`: syntax OK")
                
                if valid_results:
                    final_embed.add_field(
                        name="🔍 Validation",
                        value="\n".join(valid_results[-5:]),
                        inline=False
                    )

            await status.edit(embed=final_embed)

        except Exception as e:
            await status.edit(
                embed=discord.Embed(
                    title="❌ Error",
                    description=f"```\n{str(e)[:1500]}\n```",
                    color=0xFF0000
                ).set_footer(text="API keys check karo ya prompt simplify karo")
            )


async def setup(client):
    await client.add_cog(AICode(client))
