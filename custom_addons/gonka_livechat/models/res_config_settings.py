from odoo import fields, models


PROJECT_CONTEXT_DEFAULT = """Project overview (Odoo 19):
- The system uses Odoo as its business application platform.
- Enrollment System manages student enrollment and academic information. Its menus and records cover terms, majors, students, subjects, schedules, class schedules, teachers, enrollments, study holds, attendance, scores, supplies, certificates, and enrollment receipts.
- School System manages school students, classrooms, teachers, scores, attendance, and student transcripts. It includes a school dashboard.
- Custom Calendar provides day, week, and month event views and Cambodian public holiday synchronization.
- Business Overview Dashboard summarizes linked book products, posted sales and purchase accounting lines, and internal stock quantities for authorized Odoo administrators.
- Gonka AI answers general questions from this project context. It cannot look up live student, customer, accounting, or inventory records; mention this only if a visitor asks for a specific private/live record.

Website / organization facts:
Add the public organization name, services, opening hours, location, contact details, and visitor FAQs below. Do not add passwords, API keys, student/customer personal data, or confidential records."""


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    gonka_api_key = fields.Char(
        string="Gonka API Key",
        config_parameter="gonka_livechat.api_key",
        groups="base.group_system",
    )
    gonka_model = fields.Char(
        string="Gonka Model",
        config_parameter="gonka_livechat.model",
        default="deepseek-ai/DeepSeek-V4-Flash-0731",
        groups="base.group_system",
    )
    gonka_project_context = fields.Text(
        string="Project Knowledge",
        default=PROJECT_CONTEXT_DEFAULT,
        groups="base.group_system",
    )

    def get_values(self):
        values = super().get_values()
        values["gonka_project_context"] = self.env["ir.config_parameter"].sudo().get_param(
            "gonka_livechat.project_context", PROJECT_CONTEXT_DEFAULT
        )
        return values

    def set_values(self):
        super().set_values()
        self.env["ir.config_parameter"].sudo().set_param(
            "gonka_livechat.project_context", self.gonka_project_context or ""
        )
