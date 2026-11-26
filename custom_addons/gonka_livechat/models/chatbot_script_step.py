from odoo import models
from odoo.addons.mail.tools.discuss import Store


class ChatbotScriptStep(models.Model):
    _inherit = "chatbot.script.step"

    def _to_store_defaults(self, target):
        values = super()._to_store_defaults(target)
        if self.env["ir.config_parameter"].sudo().get_param("gonka_livechat.api_key"):
            return [
                Store.Attr("message", "Hello! I am Gonka AI. How can I help you today?")
                if value == "message"
                else Store.Attr("step_type", "free_input_single")
                if value == "step_type"
                else value
                for value in values
            ]
        return values
