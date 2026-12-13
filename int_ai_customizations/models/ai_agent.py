import os

from odoo import _, api, fields, models
from odoo.addons.ai.utils.llm_providers import PROVIDERS, get_provider_for_embedding_model
from odoo.exceptions import UserError

from .anthropic_messages import ANTHROPIC_MODELS, is_anthropic_model


class AIAgent(models.Model):
    _inherit = "ai.agent"

    # The base selection is a method on the AI app. Pointing this field at our
    # own method name makes the dropdown include Claude without replacing the
    # OpenAI and Google choices.
    llm_model = fields.Selection(
        selection="_int_llm_model_selection",
        string="LLM Model",
        default="gpt-4o",
        required=True,
    )

    @api.model
    def _int_llm_model_selection(self):
        selection = list(super()._get_llm_model_selection())
        known = {model_id for model_id, _label in selection}
        for model_id, label in ANTHROPIC_MODELS:
            if model_id not in known:
                selection.append((model_id, label))
        return selection

    def _int_embedding_provider(self):
        """Document search stays on OpenAI or Google. Claude has no embeddings."""
        self.ensure_one()
        available = []
        params = self.env["ir.config_parameter"].sudo()
        if params.get_param("ai.google_key") or os.getenv("ODOO_AI_GEMINI_TOKEN"):
            available.append("google")
        if params.get_param("ai.openai_key") or os.getenv("ODOO_AI_CHATGPT_TOKEN"):
            available.append("openai")
        if not available:
            return None
        checksums = [checksum for checksum in self.sources_ids.mapped("attachment_id.checksum") if checksum]
        if checksums and len(available) > 1:
            existing = self.env["ai.embedding"].sudo().search([
                ("checksum", "in", checksums),
            ], limit=1)
            if existing:
                try:
                    provider = get_provider_for_embedding_model(self.env, existing.embedding_model)
                except UserError:
                    provider = None
                if provider in available:
                    return provider
        return available[0]

    def _int_embedding_model_name(self, provider_name):
        for provider in PROVIDERS:
            if getattr(provider, "name", None) == provider_name:
                return provider.embedding_model
        return None

    def _get_provider(self):
        self.ensure_one()
        if is_anthropic_model(self.llm_model):
            if self.env.context.get("int_ai_for_embedding"):
                provider = self._int_embedding_provider()
                if not provider:
                    raise UserError(_(
                        "Document search needs an OpenAI or Google API key. "
                        "An Anthropic key does not create embeddings."
                    ))
                return provider
            return "anthropic"
        return super()._get_provider()

    def _get_embedding_model(self):
        self.ensure_one()
        if is_anthropic_model(self.llm_model):
            provider = self._int_embedding_provider()
            if provider:
                model_name = self._int_embedding_model_name(provider)
                if model_name:
                    return model_name
            if self.sources_ids:
                raise UserError(_(
                    "Document search needs an OpenAI or Google API key. "
                    "An Anthropic key does not create embeddings."
                ))
            # No documents to index. A model change still asks for an embedding
            # name, and no request is sent.
            for provider in PROVIDERS:
                model_name = getattr(provider, "embedding_model", None)
                if model_name:
                    return model_name
            raise UserError(_(
                "Document search needs an OpenAI or Google API key. "
                "An Anthropic key does not create embeddings."
            ))
        return super()._get_embedding_model()

    def _build_rag_context(self, prompt):
        self.ensure_one()
        if (
            is_anthropic_model(self.llm_model)
            and self.sources_ids
            and not self.env.context.get("int_ai_for_embedding")
        ):
            if not self._int_embedding_provider():
                raise UserError(_(
                    "Document search needs an OpenAI or Google API key. "
                    "An Anthropic key does not create embeddings."
                ))
            return self.with_context(int_ai_for_embedding=True)._build_rag_context(prompt)
        return super()._build_rag_context(prompt)
