from odoo import api, fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    # These are deliberately non-stored computed links. The authoritative
    # relation lives on school.student.user_id / school.teacher.user_id.
    # This avoids requiring custom columns on res_users and still supports
    # record-rule expressions such as user.school_student_id.shift.
    school_student_id = fields.Many2one(
        'school.student', string='School Student Profile',
        compute='_compute_school_profile_links', compute_sudo=True,
    )
    school_teacher_id = fields.Many2one(
        'school.teacher', string='School Teacher Profile',
        compute='_compute_school_profile_links', compute_sudo=True,
    )

    @api.depends('partner_id')
    def _compute_school_profile_links(self):
        if not self.ids:
            for user in self:
                user.school_student_id = False
                user.school_teacher_id = False
            return

        students = self.env['school.student'].sudo().search([
            ('user_id', 'in', self.ids),
        ])
        teachers = self.env['school.teacher'].sudo().search([
            ('user_id', 'in', self.ids),
        ])
        students_by_user = {record.user_id.id: record for record in students if record.user_id}
        teachers_by_user = {record.user_id.id: record for record in teachers if record.user_id}

        for user in self:
            user.school_student_id = students_by_user.get(user.id, False)
            user.school_teacher_id = teachers_by_user.get(user.id, False)
