from odoo import models
from odoo.addons.mail.tools.discuss import Store


class ChatbotScript(models.Model):
    _inherit = "chatbot.script"

    def _get_welcome_steps(self):
        if self.env["ir.config_parameter"].sudo().get_param("gonka_livechat.api_key"):
            return self.script_step_ids[:1]
        return super()._get_welcome_steps()

    def _to_store_defaults(self, target):
        values = super()._to_store_defaults(target)
        if self.env["ir.config_parameter"].sudo().get_param("gonka_livechat.api_key"):
            gonka_partner = self.env.ref("gonka_livechat.gonka_ai_partner")
            return [
                Store.Attr("title", "Gonka AI")
                if value == "title"
                else Store.One(
                    "operator_partner_id",
                    ["name", "avatar_128"],
                    value=gonka_partner,
                )
                if isinstance(value, Store.Relation)
                and value.field_name == "operator_partner_id"
                else value
                for value in values
            ]
        return values

    def _post_welcome_steps(self, discuss_channel):
        if self.env["ir.config_parameter"].sudo().get_param("gonka_livechat.api_key"):
            return self.env["mail.message"]
        return super()._post_welcome_steps(discuss_channel)
