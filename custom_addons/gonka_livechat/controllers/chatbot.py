from odoo import http
from odoo.addons.im_livechat.controllers.chatbot import LivechatChatbotScriptController
from odoo.addons.im_livechat.controllers.cors.chatbot import CorsLivechatChatbotScriptController
from odoo.addons.im_livechat.tools.misc import force_guest_env
from odoo.addons.mail.tools.discuss import Store, add_guest_to_context
from odoo.http import request


class GonkaChatbotControllerMixin:
    def _gonka_complete_chatbot_step(self, channel_id, data_id):
        channel = request.env["discuss.channel"].sudo().browse(channel_id).exists()
        api_key = request.env["ir.config_parameter"].sudo().get_param(
            "gonka_livechat.api_key"
        )
        if not (channel and channel.channel_type == "livechat" and api_key):
            return None

        # This route is public and receives a channel ID from the browser. Never
        # use sudo() alone as authorization: confirm the active visitor is a
        # member of that exact live-chat conversation before reading its bot step.
        partner, guest = request.env["res.partner"]._get_current_persona()
        is_channel_member = bool(channel.channel_member_ids.filtered(
            lambda member: (partner and member.partner_id == partner)
            or (guest and member.guest_id == guest)
        ))
        if not is_channel_member:
            return None

        step = channel.chatbot_current_step_id
        if not step:
            return None

        bot_partner = request.env.ref("gonka_livechat.gonka_ai_partner")
        step_message = channel.chatbot_message_ids.filtered(
            lambda chatbot_message: chatbot_message.script_step_id == step
            and chatbot_message.mail_message_id.author_id == bot_partner
        ).sorted("id", reverse=True)[:1].mail_message_id
        if not step_message:
            return None

        store = Store(bus_channel=partner or guest)
        store.data_id = data_id
        store.add(channel)
        store.add_model_values(
            "ChatbotStep",
            {
                "id": (step.id, step_message.id),
                "scriptStep": step.id,
                "message": step_message.id,
                "isLast": True,
            },
        )
        store.resolve_data_request(
            chatbot_step={"scriptStep": step.id, "message": step_message.id}
        )
        store.bus_send()
        return store.get_result()


class GonkaLivechatChatbotController(
    GonkaChatbotControllerMixin, LivechatChatbotScriptController
):
    @http.route("/chatbot/step/trigger", type="jsonrpc", auth="public")
    @add_guest_to_context
    def chatbot_trigger_step(self, channel_id, chatbot_script_id=None, data_id=None):
        response = self._gonka_complete_chatbot_step(channel_id, data_id)
        if response is not None:
            return response
        return super().chatbot_trigger_step(
            channel_id, chatbot_script_id=chatbot_script_id, data_id=data_id
        )


class GonkaCorsLivechatChatbotController(
    GonkaChatbotControllerMixin, CorsLivechatChatbotScriptController
):
    @http.route("/chatbot/cors/step/trigger", type="jsonrpc", auth="public", cors="*")
    def cors_chatbot_trigger_step(self, guest_token, channel_id, chatbot_script_id=None, data_id=None):
        force_guest_env(guest_token)
        response = self._gonka_complete_chatbot_step(channel_id, data_id)
        if response is not None:
            return response
        return super().cors_chatbot_trigger_step(
            guest_token,
            channel_id,
            chatbot_script_id=chatbot_script_id,
            data_id=data_id,
        )
