# AI Customizations

Adds an Anthropic API key to the AI app, next to the ChatGPT and Gemini keys.

## Settings

Install **AI Customizations**, then open AI → Configuration → Settings. Tick **Use your own Anthropic account** and paste the key. It is stored as `ai.anthropic_key` (admins only). The same key can be supplied as the environment variable `ODOO_AI_ANTHROPIC_TOKEN`.

Claude Sonnet 5.5, Opus 5.5, and Haiku 5.5 then appear on an agent's model list. Document search still needs an OpenAI or Google key, because Claude does not create embeddings.
