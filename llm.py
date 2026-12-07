import asyncio
import logging
import math
import os
from typing import AsyncGenerator, Dict, List, Optional

from dotenv import load_dotenv
from memory import ConversationMemory
from utils.groq_client import get_async_groq_client

load_dotenv()

logger = logging.getLogger("VoiceDesk.LLM")


def _parse_float_env(
    name: str,
    default: float,
    *,
    min_value: float,
    max_value: Optional[float] = None,
) -> float:
    try:
        val = float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    if not math.isfinite(val) or val < min_value:
        return default
    if max_value is not None and val > max_value:
        return default
    return val


def _parse_int_env(name: str, default: int, *, min_value: int) -> int:
    try:
        val = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return val if val >= min_value else default


DEFAULT_LLM_MODEL = (os.getenv("VOICEDESK_MODEL") or "").strip() or "llama-3.3-70b-versatile"
DEFAULT_LLM_TIMEOUT = _parse_float_env("VOICEDESK_LLM_TIMEOUT", 30.0, min_value=0.1)
DEFAULT_TEMPERATURE = _parse_float_env("VOICEDESK_TEMPERATURE", 0.7, min_value=0.0, max_value=2.0)
DEFAULT_MAX_TOKENS = _parse_int_env("VOICEDESK_MAX_TOKENS", 512, min_value=1)


def _build_messages(
    system_prompt: str,
    memory: Optional[ConversationMemory],
    user_text: str,
) -> List[Dict[str, str]]:
    messages: List[Dict[str, str]] = []

    if system_prompt and system_prompt.strip():
        messages.append({"role": "system", "content": system_prompt.strip()})

    if memory is not None:
        messages.extend(memory.get_history())

    clean_user = user_text.strip()
    if not (
        messages
        and messages[-1].get("role") == "user"
        and messages[-1].get("content") == clean_user
    ):
        messages.append({"role": "user", "content": clean_user})
    return messages


async def generate_response_stream(
    user_text: str,
    system_prompt: str,
    memory: Optional[ConversationMemory] = None,
    model: str = DEFAULT_LLM_MODEL,
    temperature: float = DEFAULT_TEMPERATURE,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: float = DEFAULT_LLM_TIMEOUT,
) -> AsyncGenerator[str, None]:
    clean_user_text = user_text.strip() if user_text else ""
    if not clean_user_text:
        yield "I couldn't hear anything. Could you please repeat that?"
        return

    client = get_async_groq_client()
    if client is None:
        yield "I'm currently running in offline mode. Please configure your GROQ_API_KEY in .env."
        return

    messages = _build_messages(system_prompt, memory, clean_user_text)

    try:
        stream = await asyncio.wait_for(
            client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_completion_tokens=max_tokens,
                stream=True,
            ),
            timeout=timeout,
        )

        async for chunk in stream:
            choices = getattr(chunk, "choices", [])
            if choices and hasattr(choices[0], "delta"):
                token = getattr(choices[0].delta, "content", None)
                if token:
                    yield token

    except asyncio.TimeoutError:
        logger.error(f"LLM request timed out after {timeout} seconds.")
        yield "The request timed out. Please try again in a moment."
    except Exception as exc:
        logger.error(f"LLM streaming generation error: {exc}")
        yield "Sorry, I encountered an issue processing your request."


async def generate_response_async(
    user_text: str,
    system_prompt: str,
    memory: Optional[ConversationMemory] = None,
    model: str = DEFAULT_LLM_MODEL,
    temperature: float = DEFAULT_TEMPERATURE,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: float = DEFAULT_LLM_TIMEOUT,
) -> str:
    clean_user_text = user_text.strip() if user_text else ""
    if not clean_user_text:
        return "I couldn't hear anything. Could you please repeat that?"

    client = get_async_groq_client()
    if client is None:
        return "I'm currently running in offline mode. Please configure your GROQ_API_KEY in .env."

    messages = _build_messages(system_prompt, memory, clean_user_text)

    try:
        completion = await asyncio.wait_for(
            client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_completion_tokens=max_tokens,
                stream=False,
            ),
            timeout=timeout,
        )
        choices = getattr(completion, "choices", [])
        if choices and hasattr(choices[0], "message"):
            content = getattr(choices[0].message, "content", "")
            if content:
                return content.strip()
    except asyncio.TimeoutError:
        logger.error(f"LLM async request timed out after {timeout} seconds.")
        return "The request timed out. Please try again in a moment."
    except Exception as exc:
        logger.warning(f"Direct non-streaming completion fallback: {exc}")

    full_text = ""
    async for chunk in generate_response_stream(
        user_text=clean_user_text,
        system_prompt=system_prompt,
        memory=memory,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
    ):
        full_text += chunk
    return full_text.strip()


def generate_response(
    user_text: str,
    system_prompt: str,
    memory: Optional[ConversationMemory] = None,
    model: str = DEFAULT_LLM_MODEL,
    temperature: float = DEFAULT_TEMPERATURE,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: float = DEFAULT_LLM_TIMEOUT,
) -> str:
    try:
        return asyncio.run(
            generate_response_async(
                user_text=user_text,
                system_prompt=system_prompt,
                memory=memory,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=timeout,
            )
        )
    except Exception as exc:
        logger.error(f"Sync LLM generation error: {exc}")
        return "I'm sorry, an error occurred while generating the response."
