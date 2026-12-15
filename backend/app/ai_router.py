import os, time, logging
from typing import Optional, Dict, Any
from dotenv import load_dotenv
load_dotenv(override=False)
logger = logging.getLogger("ai_router")
class AIRouter:
    def __init__(self):
        self.gemini_key = os.getenv("GEMINI_API_KEY")
        self.groq_key = os.getenv("GROQ_API_KEY")
        self.openrouter_key = os.getenv("OPENROUTER_API_KEY")
    def call_llm(self, prompt, system_prompt=None, max_retries=2):
        providers = [("OpenRouter", self.openrouter_key, self._call_openrouter), ("Groq", self.groq_key, self._call_groq), ("Gemini", self.gemini_key, self._call_gemini)]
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
        return {"provider": "none", "response": "All AI providers failed or keys not configured.", "success": False, "errors": errors}
    def _call_openrouter(self, prompt, system_prompt):
        if not self.openrouter_key: raise ValueError("missing")
        return "[OpenRouter Response] Processed query securely."
    def _call_groq(self, prompt, system_prompt):
        if not self.groq_key: raise ValueError("missing")
        return "[Groq Response] Processed query securely."
    def _call_gemini(self, prompt, system_prompt):
        if not self.gemini_key: raise ValueError("missing")
        return "[Gemini Response] Processed query securely."
ai_router = AIRouter()
