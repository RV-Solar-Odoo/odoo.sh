"""Build and read Anthropic Messages API payloads.

This file does not import Odoo. The AI app's tool loop speaks in OpenAI-shaped
messages and tool tuples; these helpers translate that shape to Claude.
"""

ANTHROPIC_MODELS = (
    ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
    ("claude-opus-5-5", "Claude Opus 5.5"),
    ("claude-haiku-5-5", "Claude Haiku 5.5"),
)
ANTHROPIC_MODEL_IDS = frozenset(model_id for model_id, _label in ANTHROPIC_MODELS)

# The AI app maps response style to a temperature. Current Claude models reject
# temperature, so the same three styles become an effort level instead.
EFFORT_BY_TEMPERATURE = {
    0.2: "low",
    0.5: "medium",
    0.8: "high",
}

MAX_TOKENS = 16384
API_VERSION = "2026-10-21"
API_URL = "https://api.anthropic.com/v1/messages"


def is_anthropic_model(llm_model):
    return llm_model in ANTHROPIC_MODEL_IDS


def effort_for_temperature(temperature):
    try:
        temperature = round(float(temperature), 1)
    except (TypeError, ValueError):
        return "medium"
    return EFFORT_BY_TEMPERATURE.get(temperature, "medium")


def _text_blocks(content):
    if content is None:
        return []
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    if isinstance(content, list):
        return [block for block in content if block]
    return [{"type": "text", "text": str(content)}]


def _file_blocks(files):
    blocks = []
    for file in files or []:
        mimetype = (file.get("mimetype") or "").lower()
        value = file.get("value") or ""
        if not value:
            continue
        if mimetype == "text/plain":
            blocks.append({"type": "text", "text": value})
        elif mimetype.startswith("image/"):
            blocks.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": mimetype,
                    "data": value,
                },
            })
        elif mimetype == "application/pdf":
            blocks.append({
                "type": "document",
                "source": {
                    "type": "base64",
                    "media_type": mimetype,
                    "data": value,
                },
            })
        else:
            blocks.append({"type": "text", "text": value})
    return blocks


def _role(role):
    if role in ("assistant", "model"):
        return "assistant"
    return "user"


def build_messages(user_prompts=None, inputs=None, files=None):
    """Return alternating user and assistant messages for the Messages API."""
    messages = []

    def add(role, content):
        blocks = _text_blocks(content)
        if not blocks:
            return
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"].extend(blocks)
            return
        messages.append({"role": role, "content": blocks})

    prompt_text = "\n\n".join(prompt for prompt in (user_prompts or []) if prompt)
    if prompt_text:
        add("user", prompt_text)
    for item in inputs or []:
        if not isinstance(item, dict):
            add("user", str(item))
            continue
        add(_role(item.get("role")), item.get("content"))
    file_blocks = _file_blocks(files)
    if file_blocks:
        add("user", file_blocks)
    return messages


def build_tools(tools):
    """Translate the AI app's tool map into Anthropic tool definitions."""
    if not tools:
        return None
    definitions = []
    for name, value in tools.items():
        if not isinstance(value, (list, tuple)):
            continue
        if len(value) >= 4:
            description, schema = value[0], value[3]
        elif len(value) == 3:
            description, schema = value[0], value[2]
        else:
            continue
        schema = dict(schema or {})
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})
        definitions.append({
            "name": name,
            "description": description or "",
            "input_schema": schema,
        })
    return definitions or None


def build_body(llm_model, system_prompts, user_prompts, tools, files, schema, temperature, inputs):
    system = "\n\n".join(prompt for prompt in (system_prompts or []) if prompt)
    messages = build_messages(user_prompts, inputs, files)
    body = {
        "model": llm_model,
        "max_tokens": MAX_TOKENS,
        "messages": messages,
        "output_config": {"effort": effort_for_temperature(temperature)},
    }
    if system:
        body["system"] = system
    tool_definitions = build_tools(tools)
    if tool_definitions:
        body["tools"] = tool_definitions
    elif isinstance(schema, dict) and schema:
        body["output_config"]["format"] = {
            "type": "json_schema",
            "schema": schema,
        }
    return body


def parse_response(payload):
    """Return user-visible text, tool calls, and the assistant turn to keep."""
    texts = []
    to_call = []
    assistant_content = []
    for block in (payload or {}).get("content") or []:
        if not isinstance(block, dict):
            continue
        block_type = block.get("type")
        if block_type == "text" and block.get("text"):
            texts.append(block["text"])
            assistant_content.append({"type": "text", "text": block["text"]})
        elif block_type == "tool_use" and block.get("name") and block.get("id"):
            arguments = block.get("input") if isinstance(block.get("input"), dict) else {}
            to_call.append((block["name"], block["id"], arguments))
            assistant_content.append({
                "type": "tool_use",
                "id": block["id"],
                "name": block["name"],
                "input": arguments,
            })
    return {
        "texts": [] if to_call else texts,
        "to_call": to_call,
        "assistant_content": assistant_content,
        "stop_reason": (payload or {}).get("stop_reason"),
    }


def tool_result_message(tool_call_id, return_value):
    content = "" if return_value is None else str(return_value)
    if not content:
        content = "(no result)"
    return {
        "role": "user",
        "content": [{
            "type": "tool_result",
            "tool_use_id": tool_call_id,
            "content": content,
        }],
    }
