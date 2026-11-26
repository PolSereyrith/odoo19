{
    "name": "Gonka AI Live Chat",
    "version": "19.0.1.16.2",
    "category": "Website/Live Chat",
    "summary": "Let Gonka AI reply to website Live Chat visitors",
    "license": "LGPL-3",
    "depends": ["im_livechat", "base_setup"],
    "data": ["data/gonka_bot.xml", "data/reply_cron.xml", "views/res_config_settings_views.xml"],
    "assets": {
        "im_livechat.assets_embed_core": [
            "gonka_livechat/static/src/js/gonka_livechat_chatbot.js",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
