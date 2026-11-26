{
    "name": "Custom Calendar",
    "version": "19.0.1.0.2",
    "summary": "Calendar events and Cambodian public holidays",
    "description": """
        A standalone calendar with day, week, and month views,
        event management, dark styling, and scheduled public-holiday sync.
    """,
    "category": "Productivity",
    "license": "LGPL-3",
    "depends": ["base", "web", "school_system"],
    "data": [
        "security/ir.model.access.csv",
        "data/holiday_sync_cron.xml",
        "views/calendar_event_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "custom_calendar/static/src/scss/calendar_dark.scss",
            "custom_calendar/static/src/js/calendar_holiday_sidebar.js",
        ],
    },
    "installable": True,
    "application": True,
}