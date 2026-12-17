import os, time, logging
import httpx
from typing import Optional, Dict, Any
from dotenv import load_dotenv
load_dotenv(override=False)
logger = logging.getLogger("ai_router")

class AIRouter:
    def __init__(self):
        self.gemini_key = os.getenv("GEMINI_API_KEY")
        self.groq_key = os.getenv("GROQ_API_KEY")
        self.openrouter_key = os.getenv("OPENROUTER_API_KEY")
        self.openrouter_model = os.getenv("OPENROUTER_MODEL", "deepseek/deepseek-chat")
        self.groq_model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    def call_llm(self, prompt, system_prompt=None, max_retries=2):
        # Sesuai ekspektasi test_ai_router.py (OpenRouter -> Groq -> Gemini)
        providers = [
            ("OpenRouter", self.openrouter_key, self._call_openrouter),
            ("Groq", self.groq_key, self._call_groq),
            ("Gemini", self.gemini_key, self._call_gemini)
        ]
        errors = []
        for name, key, handler in providers:
            if not key:
                logger.info(f"Provider {name} skipped: API key not set")
                continue
            for attempt in range(max_retries + 1):
                try:
                    response = handler(prompt, system_prompt)
                    return {"provider": name, "response": response, "success": True}
                except Exception as e:
                    err = f"{name} attempt {attempt+1} failed: {e}"
                    logger.warning(err)
                    errors.append(err)
                    if attempt < max_retries:
                        time.sleep(1 * (attempt + 1))
        return {
            "provider": "none",
            "response": "All AI providers failed or keys not configured. Semakin gagal, fakta data toko dan profit SQL tetap utuh.",
            "success": False,
            "errors": errors
        }

    def _call_groq(self, prompt, system_prompt):
        if not self.groq_key: 
            raise ValueError("missing")
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.groq_key}",
            "Content-Type": "application/json"
        }
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        payload = {
            "model": self.groq_model,
            "messages": messages,
            "temperature": 0.3
        }
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

    def _call_gemini(self, prompt, system_prompt):
        if not self.gemini_key: 
            raise ValueError("missing")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent"
        headers = {
            "x-goog-api-key": self.gemini_key,
            "Content-Type": "application/json"
        }
        contents = []
        if system_prompt:
            contents.append({"role": "user", "parts": [{"text": f"System Instruction: {system_prompt}"}]})
        contents.append({"role": "user", "parts": [{"text": prompt}]})
        
        payload = {
            "contents": contents
        }
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates", [])
            if not candidates:
                raise ValueError("Gemini returned empty candidates")
            parts = candidates[0].get("content", {}).get("parts", [])
            text_parts = [p.get("text", "") for p in parts if "text" in p]
            return "".join(text_parts)

    def _call_openrouter(self, prompt, system_prompt):
        if not self.openrouter_key: 
            raise ValueError("missing")
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.openrouter_key}",
            "Content-Type": "application/json"
        }
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        payload = {
            "model": self.openrouter_model,
            "messages": messages,
            "temperature": 0.3
        }
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

ai_router = AIRouter()


