from odoo import fields, models


class EnrollmentSubject(models.Model):
    _name = 'enroll.subject'
    _description = 'Subject'
    _rec_name = 'name'
    _order = 'year_level, code, name'

    name = fields.Char(
        string='Subject Name',
        required=True,
    )

    code = fields.Char(
        string='Subject Code',
        required=True,
        copy=False,
    )

    year_level = fields.Selection(
        [
            ('1', 'Year 1'),
            ('2', 'Year 2'),
            ('3', 'Year 3'),
            ('4', 'Year 4'),
        ],
        string='Available Year',
        required=True,
    )

    credit = fields.Float(
        string='Credits',
        default=0.0,
    )

    description = fields.Text(
        string='Description',
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )