"""Send Claude models through the Anthropic Messages API.

The AI service is a plain Python class, not an Odoo model, and it only
constructs OpenAI and Google clients. Extending its request methods is what
lets the existing agent, tool, and document flow call Claude.
"""

import logging
import os

from odoo import _
from odoo.addons.ai.utils import llm_providers
from odoo.addons.ai.utils.llm_api_service import LLMApiService
from odoo.exceptions import UserError

from .anthropic_messages import (
    API_URL,
    API_VERSION,
    build_body,
    is_anthropic_model,
    parse_response,
    tool_result_message,
)

_logger = logging.getLogger(__name__)


def _api_token(env):
    parameter = env["ir.config_parameter"].sudo().get_param("ai.anthropic_key")
    if parameter:
        return parameter
    # Same pattern as the OpenAI and Google keys, which also accept an env var.
    return os.getenv("ODOO_AI_ANTHROPIC_TOKEN")


def _error_message(response):
    message = ""
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            message = error.get("message") or ""
        elif isinstance(error, str):
            message = error
    if not message:
        message = (response.text or "").strip()[:500] or (response.reason or "")
    return message


def _post_message(token, body):
    import requests

    try:
        response = requests.post(
            API_URL,
            headers={
                "x-api-key": token,
                "anthropic-version": API_VERSION,
                "content-type": "application/json",
            },
            json=body,
            timeout=120,
        )
    except requests.exceptions.RequestException as error:
        _logger.warning("Anthropic request failed: %s", error)
        raise UserError(_("Anthropic could not be reached. Try again in a moment.")) from None
    if response.status_code == 401:
        raise UserError(_("Your Anthropic API key seems incorrect. Update it in Settings."))
    if response.status_code >= 400:
        _logger.warning("Anthropic request failed (%s): %s", response.status_code, _error_message(response))
        raise UserError(_error_message(response) or _("Anthropic rejected the request."))
    try:
        return response.json()
    except ValueError:
        raise UserError(_("Anthropic returned a response that could not be read.")) from None


def _request_anthropic(service, llm_model, system_prompts, user_prompts, tools=None,
                       files=None, schema=None, temperature=0.2, inputs=(), web_grounding=False):
    token = _api_token(service.env)
    if not token:
        raise UserError(_("No API key set for provider '%s'", "anthropic"))
    body = build_body(
        llm_model,
        system_prompts,
        user_prompts,
        tools,
        files,
        schema,
        temperature,
        inputs,
    )
    if not body["messages"]:
        raise UserError(_("There is no message to send to Anthropic."))
    payload = _post_message(token, body)
    parsed = parse_response(payload)
    if parsed["stop_reason"] == "max_tokens" and parsed["to_call"]:
        raise UserError(_("The reply was cut off before a tool could finish. Try a shorter request."))
    next_inputs = list(inputs or [])
    if parsed["to_call"]:
        next_inputs.append({
            "role": "assistant",
            "content": parsed["assistant_content"],
        })
    return parsed["texts"], parsed["to_call"], next_inputs


def _install():
    if getattr(LLMApiService, "_int_anthropic_ready", False):
        return
    required = ("_request_llm", "_get_api_token", "_build_tool_call_response")
    missing = [name for name in required if not hasattr(LLMApiService, name)]
    if missing:
        raise ImportError(
            "AI Customizations cannot extend this version of the AI app. Missing: "
            + ", ".join(missing)
        )

    original_init = LLMApiService.__init__
    original_token = LLMApiService._get_api_token
    original_request = LLMApiService._request_llm
    original_tool_result = LLMApiService._build_tool_call_response
    original_get_provider = llm_providers.get_provider

    def _init(self, env, provider="openai", *args, **kwargs):
        if provider == "anthropic":
            self.provider = "anthropic"
            self.env = env
            self.base_url = "https://api.anthropic.com"
            return None
        return original_init(self, env, provider, *args, **kwargs)

    def _get_api_token(self):
        if self.provider == "anthropic":
            token = _api_token(self.env)
            if not token:
                raise UserError(_("No API key set for provider '%s'", "anthropic"))
            return token
        return original_token(self)

    def _request_llm(self, *args, **kwargs):
        if self.provider != "anthropic":
            return original_request(self, *args, **kwargs)
        llm_model = kwargs.get("llm_model", args[0] if args else None)
        system_prompts = kwargs.get("system_prompts", args[1] if len(args) > 1 else [])
        user_prompts = kwargs.get("user_prompts", args[2] if len(args) > 2 else [])
        return _request_anthropic(
            self,
            llm_model,
            system_prompts,
            user_prompts,
            tools=kwargs.get("tools"),
            files=kwargs.get("files"),
            schema=kwargs.get("schema"),
            temperature=kwargs.get("temperature", 0.2),
            inputs=kwargs.get("inputs") or [],
            web_grounding=kwargs.get("web_grounding") or False,
        )

    def _build_tool_call_response(self, tool_call_id, return_value):
        if self.provider == "anthropic":
            return tool_result_message(tool_call_id, return_value)
        return original_tool_result(self, tool_call_id, return_value)

    def get_provider(env, llm_model):
        if is_anthropic_model(llm_model):
            return "anthropic"
        return original_get_provider(env, llm_model)

    LLMApiService.__init__ = _init
    LLMApiService._get_api_token = _get_api_token
    LLMApiService._request_llm = _request_llm
    LLMApiService._build_tool_call_response = _build_tool_call_response
    LLMApiService._int_anthropic_ready = True
    llm_providers.get_provider = get_provider


_install()
