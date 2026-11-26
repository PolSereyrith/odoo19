import logging

import requests

from odoo import models
from odoo.tools import html2plaintext, plaintext2html
from .res_config_settings import PROJECT_CONTEXT_DEFAULT


_logger = logging.getLogger(__name__)


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    def _to_store(self, store, fields):
        if self.env["ir.config_parameter"].sudo().get_param("gonka_livechat.api_key"):
            fields = [field for field in fields if field != "chatbot_current_step"]
        return super()._to_store(store, fields)

    def _message_post_after_hook(self, message, msg_vals):
        result = super()._message_post_after_hook(message, msg_vals)
        is_livechat_visitor = bool(message.author_guest_id)
        if not is_livechat_visitor and message.author_id:
            is_livechat_visitor = bool(
                self.sudo().livechat_channel_member_history_ids.filtered(
                    lambda history: history.partner_id == message.author_id
                    and history.livechat_member_type == "visitor"
                )
            )
        if (
            self.channel_type == "livechat"
            and is_livechat_visitor
            and not self.env.context.get("gonka_livechat_skip")
            and not self.livechat_end_dt
        ):
            self._gonka_livechat_reply(message)
        return result

    def _gonka_livechat_reply(self, visitor_message):
        """Queue a reply; do not block visitor message posting on the API."""
        self.ensure_one()
        api_key = self.env["ir.config_parameter"].sudo().get_param("gonka_livechat.api_key")
        content = html2plaintext(visitor_message.body or "").strip()
        if not api_key or not content:
            return False
        self.env["gonka.livechat.reply.job"].sudo().enqueue(self, visitor_message)
        return True

    def _gonka_post_welcome(self):
        self.ensure_one()
        self._gonka_post_as_bot("Hi! I’m Gonka AI. How can I help?")
        return self.env["mail.message"].search(
            [
                ("model", "=", "discuss.channel"),
                ("res_id", "=", self.id),
                ("author_id", "=", self.env.ref("gonka_livechat.gonka_ai_partner").id),
            ],
            order="id desc",
            limit=1,
        )

    def _gonka_request(self, api_key, model, messages):
        if not api_key:
            return ""
        try:
            response = requests.post(
                "https://proxy.gonkabroker.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": messages,
                    "max_tokens": 180,
                    "temperature": 0.6,
                    "stream": False,
                },
                timeout=(5, 45),
            )
            response.raise_for_status()
            answer = response.json()["choices"][0]["message"]["content"]
            if isinstance(answer, list):
                answer = "\n".join(
                    part.get("text", "")
                    for part in answer
                    if part.get("type") == "text"
                )
            answer = str(answer or "").strip()
            if not answer:
                raise ValueError("Gonka returned an empty response")

            return answer
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
            _logger.exception("Gonka Live Chat request failed for channel %s", self.id)
            return ""

    def _gonka_post_as_bot(self, answer):
        self.ensure_one()
        bot_partner = self.env.ref("gonka_livechat.gonka_ai_partner")
        bot_member = self.sudo().channel_member_ids.filtered(
            lambda member: member.partner_id == bot_partner
        )
        if not bot_member:
            bot_member = self.sudo()._add_members(
                partners=bot_partner,
                post_joined_message=False,
            )
            bot_member.livechat_member_type = "bot"
        return self.with_context(gonka_livechat_skip=True).sudo().message_post(
            author_id=bot_partner.id,
            body=plaintext2html(answer),
            message_type="comment",
            subtype_xmlid="mail.mt_comment",
        )
