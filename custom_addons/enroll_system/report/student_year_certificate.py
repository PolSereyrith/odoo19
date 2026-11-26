from odoo import api, models
from odoo.exceptions import AccessError


class StudentYearCertificateReport(models.AbstractModel):
    _name = 'report.enroll_system.report_student_year_certificate'
    _description = 'Annual Student Completion Certificate'

    @api.model
    def _get_report_values(self, docids, data=None):
        wizards = self.env['school.student.certificate.wizard'].browse(docids).exists()
        certificate_data = {}
        for wizard in wizards:
            wizard._check_student_access(wizard.school_student_id)
            if not wizard.enrollment_id:
                raise AccessError('A completed academic year must be selected.')
            certificate_data[wizard.id] = wizard.school_student_id._get_year_certificate_data(
                wizard.enrollment_id
            )
        return {
            'doc_ids': wizards.ids,
            'doc_model': 'school.student.certificate.wizard',
            'docs': wizards,
            'certificate_data': certificate_data,
        }
