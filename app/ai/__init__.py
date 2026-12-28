"""AI translators (optional, each user with their own key). If they fail, Google Translate is used.

Providers: ChatGPT with your Plus/Pro account (no key), Gemini, Claude, ChatGPT, Groq, DeepSeek, Mistral,
Grok, OpenRouter and a local server.
"""
from .base import Provider
from .chatgpt_plan import ChatGPTPlan
from .claude import Claude
from .gemini import Gemini
from .openai_compat import PRESETS, OpenAICompat, openrouter_login
from .prompt import AIError
from .secrets import decrypt_key, encrypt_key

ORDER = ["chatgpt", "gemini", "claude", "openai", "groq", "deepseek", "mistral", "xai", "openrouter", "custom"]

PROVIDERS: dict[str, Provider] = {"chatgpt": ChatGPTPlan(), "gemini": Gemini(), "claude": Claude()}
for _pid in PRESETS:
    PROVIDERS[_pid] = OpenAICompat(_pid)


def new_provider(pid: str) -> Provider:
    """A separate instance (e.g. for the 'Test' button, without touching the main client's pauses)."""
    if pid == "gemini":
        return Gemini()
    if pid == "claude":
        return Claude()
    if pid == "chatgpt":
        return PROVIDERS["chatgpt"]  # a single instance: the refresh token rotates and cannot be duplicated
    return OpenAICompat(pid)


__all__ = ["AIError", "ORDER", "PROVIDERS", "Provider", "decrypt_key", "encrypt_key", "new_provider",
           "openrouter_login"]
