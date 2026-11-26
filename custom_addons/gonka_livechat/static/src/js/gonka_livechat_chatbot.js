import { Chatbot } from "@im_livechat/core/common/chatbot_model";
import { Thread } from "@mail/core/common/thread_model";
import { patch } from "@web/core/utils/patch";

function isGonkaThread(thread) {
    return thread?.livechat_operator_id?.name === "Gonka AI";
}

patch(Chatbot.prototype, {
    async start() {
        if (isGonkaThread(this.thread)) {
            return;
        }
        return super.start(...arguments);
    },

    async processAnswer(message) {
        if (isGonkaThread(this.thread)) {
            return;
        }
        return super.processAnswer(...arguments);
    },
});

patch(Thread.prototype, {
    get composerDisabled() {
        if (isGonkaThread(this)) {
            return Boolean(this.livechat_end_dt);
        }
        return super.composerDisabled;
    },
});
