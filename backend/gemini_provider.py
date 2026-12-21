from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

# Uvicorn attaches its console handler to this logger; the root logger has no
# handler in Uvicorn's default logging configuration.
_LOGGER = logging.getLogger("uvicorn.error")


class GeminiProviderError(RuntimeError):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def _contents(messages: list[dict[str, Any]], types: Any) -> tuple[str, list[Any]]:
    system_instruction = ""
    contents: list[Any] = []
    call_names: dict[str, str] = {}

    for message in messages:
        role = message.get("role")
        if role == "system":
            system_instruction = str(message.get("content") or "")
        elif role == "user":
            contents.append(types.Content(role="user", parts=[types.Part(text=str(message.get("content") or ""))]))
        elif role == "assistant":
            original_model_content = message.get("_gemini_model_content")
            if original_model_content is not None:
                for call in message.get("tool_calls") or []:
                    function = call.get("function", {})
                    name = function.get("name")
                    if isinstance(name, str):
                        call_names[str(call.get("id") or "")] = name
                contents.append(original_model_content)
                continue
            parts = []
            content = message.get("content")
            if isinstance(content, str) and content:
                parts.append(types.Part(text=content))
            for call in message.get("tool_calls") or []:
                function = call.get("function", {})
                name = function.get("name")
                if not isinstance(name, str):
                    continue
                call_id = str(call.get("id") or uuid.uuid4())
                try:
                    arguments = json.loads(function.get("arguments", "{}"))
                except (TypeError, json.JSONDecodeError):
                    arguments = {}
                call_names[call_id] = name
                parts.append(types.Part.from_function_call(name=name, args=arguments))
            if parts:
                contents.append(types.Content(role="model", parts=parts))
        elif role == "tool":
            call_id = str(message.get("tool_call_id") or "")
            name = call_names.get(call_id)
            if not name:
                continue
            try:
                result = json.loads(message.get("content", "{}"))
            except (TypeError, json.JSONDecodeError):
                result = {"error": "The data tool returned an invalid response."}
            if not isinstance(result, dict):
                result = {"result": result}
            contents.append(types.Content(
                role="user",
                parts=[types.Part.from_function_response(name=name, response=result)],
            ))
    return system_instruction, contents


def _provider_error(error: Exception) -> GeminiProviderError:
    code = getattr(error, "code", None)
    message = str(error).lower()
    if code in (401, 403):
        return GeminiProviderError("Gemini authentication failed. Check GEMINI_API_KEY on the backend.", 503)
    if code == 429:
        if any(term in message for term in ("quota", "resource_exhausted", "billing", "limit: 0")):
            return GeminiProviderError(
                "Gemini API quota or billing needs attention. Please contact the service administrator.",
                503,
            )
        return GeminiProviderError("Gemini is temporarily rate limited. Please wait and try again.", 429)
    if isinstance(code, int) and code >= 500:
        return GeminiProviderError("Gemini is temporarily unavailable. Please try again.", 502)
    return GeminiProviderError("Gemini rejected the request. Check GEMINI_MODEL and try again.", 502)


def _log_api_error(error: Exception, api_key: str, messages: list[dict[str, Any]]) -> None:
    provider_message = str(getattr(error, "message", None) or error)
    sensitive_values: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, str):
            if len(value) >= 4:
                sensitive_values.append(value)
        elif isinstance(value, dict):
            if value.get("role") == "user" and isinstance(value.get("content"), str):
                sensitive_values.extend(token for token in re.findall(r"\b[\w-]{3,}\b", value["content"]))
            for item in value.values():
                collect(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                collect(item)

    collect(messages)
    sanitized = provider_message.replace(api_key, "[redacted]") if api_key else provider_message
    for value in sorted(set(sensitive_values), key=len, reverse=True):
        sanitized = sanitized.replace(value, "[redacted request content]")
    sanitized = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [redacted]", sanitized)
    sanitized = re.sub(r"\b(?:AIza|ya29\.)[A-Za-z0-9._-]{16,}\b", "[redacted credential]", sanitized)
    sanitized = re.sub(
        r"(?i)\b(api[_ -]?key|token|secret|credential|password)\s*[:=]\s*[^\s,;]+",
        r"\1=[redacted]", sanitized,
    )
    sanitized = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[redacted email]", sanitized, flags=re.IGNORECASE)
    sanitized = re.sub(r"(?<!\w)\+?\d[\d\s().-]{7,}\d(?!\w)", "[redacted phone]", sanitized)
    sanitized = re.sub(r"[\r\n\t]+", " ", sanitized)
    code = getattr(error, "code", None)
    _LOGGER.warning(
        "Gemini SDK error type=%s http_status=%s provider_error=%s",
        type(error).__name__, code if isinstance(code, (int, str)) else "unavailable", sanitized,
    )


async def generate(
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    tool_definitions: list[dict[str, Any]],
    tool_choice: str,
) -> dict[str, Any]:
    try:
        from google import genai
        from google.genai import errors, types
    except ImportError as exc:
        raise GeminiProviderError("The Gemini provider SDK is not installed on the backend.", 503) from exc

    try:
        declarations = [
            types.FunctionDeclaration(
                name=item["function"]["name"],
                description=item["function"]["description"],
                parameters_json_schema=item["function"]["parameters"],
            )
            for item in tool_definitions
        ]
        system_instruction, contents = _contents(messages, types)
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[types.Tool(function_declarations=declarations)],
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(
                    mode="ANY" if tool_choice == "required" else "AUTO",
                ),
            ),
            temperature=0.1,
            max_output_tokens=1200,
        )
        async with genai.Client(api_key=api_key).aio as client:
            response = await client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
    except errors.APIError as exc:
        _log_api_error(exc, api_key, messages)
        raise _provider_error(exc) from exc
    except (TimeoutError,):
        raise GeminiProviderError("The Gemini request timed out. Please try again.", 504) from None
    except Exception:
        _LOGGER.warning("Gemini provider request failed unexpectedly.")
        raise GeminiProviderError("Gemini could not complete the request. Please try again.", 502) from None

    try:
        model_content = response.candidates[0].content
        parts = model_content.parts
    except (AttributeError, IndexError, TypeError):
        raise GeminiProviderError("Gemini returned an invalid response.", 502) from None

    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for part in parts or []:
        text = getattr(part, "text", None)
        if isinstance(text, str):
            text_parts.append(text)
        function_call = getattr(part, "function_call", None)
        if function_call:
            arguments = getattr(function_call, "args", None) or {}
            tool_calls.append({
                "id": str(uuid.uuid4()),
                "function": {
                    "name": function_call.name,
                    "arguments": json.dumps(arguments, ensure_ascii=False, allow_nan=False),
                },
            })
    return {
        "content": "".join(text_parts) or None,
        "tool_calls": tool_calls,
        "_gemini_model_content": model_content,
    }
