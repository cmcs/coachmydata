"""
LLM client factory — returns Anthropic (the default), Gemini or Bedrock based on LLM_PROVIDER env var
"""
import os


class ResponseTruncated(Exception):
    """The model hit its output token limit mid-response.

    Raised instead of returning the partial message: a truncated JSON plan
    otherwise surfaces as an opaque parse error that reads like a model fault
    rather than a budget one. Both clients raise this so callers can handle it
    without caring which provider is configured.
    """


def get_llm_client():
    provider = os.getenv('LLM_PROVIDER') or 'anthropic'

    if provider == 'gemini':
        from gemini_client import GeminiClient
        return GeminiClient()
    elif provider == 'anthropic':
        from anthropic_client import AnthropicClient
        return AnthropicClient()
    else:
        from bedrock_client import BedrockClient
        return BedrockClient()


def get_quick_client():
    """The client for small one-shot jobs (food estimates), or None to use the
    main one. QUICK_LLM_PROVIDER=gemini sends them to Gemini's free tier
    (QUICK_GEMINI_MODEL, default gemini-3.5-flash-lite) so they don't cost Claude tokens."""
    if os.getenv('QUICK_LLM_PROVIDER') != 'gemini' or not os.getenv('GEMINI_API_KEY'):
        return None
    from gemini_client import GeminiClient
    # 20 s: past that, falling back to the main client is quicker than waiting
    return GeminiClient(model_id=os.getenv('QUICK_GEMINI_MODEL', 'gemini-3.5-flash-lite'), timeout=20)


def get_free_chat_client():
    """Gemini for the chat drawer's Free mode (FREE_CHAT_GEMINI_MODEL), or None
    without a GEMINI_API_KEY"""
    if not os.getenv('GEMINI_API_KEY'):
        return None
    from gemini_client import GeminiClient
    # Per request, and a chat turn makes several: past this, Standard answers instead
    return GeminiClient(model_id=os.getenv('FREE_CHAT_GEMINI_MODEL', 'gemini-3.5-flash-lite'), timeout=45)
