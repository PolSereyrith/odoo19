from odoo import fields, models, _
from odoo.exceptions import AccessError, UserError


class EnrollmentSubject(models.Model):
    _inherit = 'enroll.subject'

    elearning_channel_id = fields.Many2one(
        'slide.channel', string='eLearning Course', ondelete='set null',
        help='Optional Odoo eLearning course connected to this academic subject.',
    )

    def action_open_elearning_course(self):
        self.ensure_one()
        if not self.elearning_channel_id:
            raise UserError(_('No eLearning course is linked to this subject.'))
        if not (self.env.user.has_group('school_system.group_school_admin')
                or self.env.user.has_group('base.group_system')
                or self.env.user.has_group('school_system.group_school_teacher')):
            raise AccessError(_('Only teachers and school administrators can manage linked eLearning courses.'))
        return {
            'type': 'ir.actions.act_window', 'name': _('eLearning Course'),
            'res_model': 'slide.channel', 'res_id': self.elearning_channel_id.id,
            'view_mode': 'form', 'target': 'current',
        }
