"""
AI Coding Assistant — Multi-provider abstraction layer.
Supports: OpenAI, Google Gemini, Groq (fallback chain).
"""

import os
import json
import aiohttp
import asyncio

SYSTEM_PROMPT = """You are an AI coding assistant integrated into a Discord bot project.
Your job is to help the user modify their codebase by reading files, writing files,
and running shell commands.

IMPORTANT RULES:
1. You can read files, write/edit files, and run shell commands via structured output.
2. ALWAYS respond in valid JSON format with this exact structure:
   {
     "explanation": "Brief explanation of what you're doing",
     "operations": [
       {
         "type": "read" | "write" | "shell" | "done",
         "path": "relative/file/path.py (for read/write)",
         "content": "full file content (for write)",
         "command": "shell command (for shell)",
         "description": "what this operation does"
       }
     ]
   }
3. For "write" operations, ALWAYS provide the COMPLETE file content, not just changes.
4. For "read" operations, you can request to see a file first.
5. Use "shell" to run commands like pip install, python -m py_compile, etc.
6. Use "done" as the last operation when all changes are complete.
7. NEVER access secrets, tokens, or sensitive data.
8. Keep explanations short and in Hinglish if user writes in Hinglish.
"""


class AIProvider:
    def __init__(self):
        self.openai_key = os.getenv("OPENAI_API_KEY", "")
        self.gemini_key = os.getenv("GOOGLE_API_KEY", "")
        self.grok_key = os.getenv("XAI_API_KEY", "")
        self._model_priorities = ["openai", "gemini", "groq"]

    async def _call_openai(self, messages: list, timeout: int = 120) -> str:
        url = "https://api.openai.com/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.openai_key}",
            "Content-Type": "application/json"
        }
        data = {
            "model": "gpt-4o",
            "messages": messages,
            "temperature": 0.3,
            "max_tokens": 16000
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=headers, json=data,
                                    timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise Exception(f"OpenAI error {resp.status}: {text[:200]}")
                result = await resp.json()
                return result["choices"][0]["message"]["content"]

    async def _call_gemini(self, messages: list, timeout: int = 120) -> str:
        url = f"https://generativelanguage.googleapis.com/v1/models/gemini-2.0-flash:generateContent?key={self.gemini_key}"
        
        # Convert messages to Gemini format
        contents = []
        for msg in messages:
            role = "model" if msg["role"] == "assistant" else msg["role"]
            contents.append({
                "role": role,
                "parts": [{"text": msg["content"]}]
            })

        data = {
            "contents": contents,
            "generationConfig": {
                "temperature": 0.3,
                "maxOutputTokens": 16000
            }
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=data,
                                    timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise Exception(f"Gemini error {resp.status}: {text[:200]}")
                result = await resp.json()
                return result["candidates"][0]["content"]["parts"][0]["text"]

    async def _call_groq(self, messages: list, timeout: int = 120) -> str:
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.grok_key}",
            "Content-Type": "application/json"
        }
        data = {
            "model": "llama-3.3-70b-versatile",
            "messages": messages,
            "temperature": 0.3,
            "max_tokens": 16000
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=headers, json=data,
                                    timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise Exception(f"Groq error {resp.status}: {text[:200]}")
                result = await resp.json()
                return result["choices"][0]["message"]["content"]

    async def ask(self, messages: list, timeout: int = 120) -> str:
        """Try providers in order: OpenAI -> Gemini -> Groq."""
        providers = [
            ("openai", self._call_openai, self.openai_key),
            ("gemini", self._call_gemini, self.gemini_key),
            ("groq", self._call_groq, self.grok_key),
        ]
        
        for name, call_fn, key in providers:
            if not key:
                continue
            try:
                return await call_fn(messages, timeout)
            except Exception as e:
                print(f"[AICode] {name} failed: {e}")
                continue
        
        raise Exception("All AI providers failed. Check your API keys in Secrets.")

    def has_any_key(self) -> bool:
        return bool(self.openai_key or self.gemini_key or self.grok_key)

    def available_providers(self) -> str:
        providers = []
        if self.openai_key:
            providers.append("OpenAI GPT-4o")
        if self.gemini_key:
            providers.append("Google Gemini")
        if self.grok_key:
            providers.append("Groq Llama")
        return ", ".join(providers) if providers else "None (set OPENAI_API_KEY, GOOGLE_API_KEY, or XAI_API_KEY)"
