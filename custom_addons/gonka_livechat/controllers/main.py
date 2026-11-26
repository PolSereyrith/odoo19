from odoo import http
from odoo.addons.im_livechat.controllers.main import LivechatController
from odoo.addons.mail.tools.discuss import add_guest_to_context
from odoo.http import request


class GonkaLivechatController(LivechatController):
    @http.route(
        "/im_livechat/get_session",
        methods=["POST"],
        type="jsonrpc",
        auth="public",
    )
    @add_guest_to_context
    def get_session(
        self,
        channel_id,
        previous_operator_id=None,
        chatbot_script_id=None,
        persisted=True,
        **kwargs,
    ):
        result = super().get_session(
            channel_id,
            previous_operator_id=previous_operator_id,
            chatbot_script_id=chatbot_script_id,
            persisted=persisted,
            **kwargs,
        )
        if (
            result
            and not persisted
            and request.env["ir.config_parameter"].sudo().get_param("gonka_livechat.api_key")
        ):
            store_data = result["store_data"]
            for channel_values in store_data.get("discuss.channel", []):
                if channel_values.get("id") == -1:
                    channel_values["chatbot"] = False
            store_data.pop("chatbot.script", None)
            store_data.pop("chatbot.script.step", None)
        return result
