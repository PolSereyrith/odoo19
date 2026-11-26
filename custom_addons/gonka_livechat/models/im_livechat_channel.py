from odoo import models


class LivechatChannel(models.Model):
    _inherit = "im_livechat.channel"

    def _get_livechat_discuss_channel_vals(self, /, **kwargs):
        values = super()._get_livechat_discuss_channel_vals(**kwargs)
        if (
            kwargs.get("operator_model") == "chatbot.script"
            and self.env["ir.config_parameter"].sudo().get_param("gonka_livechat.api_key")
        ):
            values["livechat_operator_id"] = self.env.ref(
                "gonka_livechat.gonka_ai_partner"
            ).id
            values["name"] = "Gonka AI"
            values["chatbot_current_step_id"] = False
        return values
