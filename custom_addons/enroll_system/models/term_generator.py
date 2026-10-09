from datetime import date

from odoo import api, models


class EnrollmentTermGenerator(models.AbstractModel):
    _name = 'enroll.term.generator'
    _description = 'Academic Term Generator'

    @api.model
    def generate_terms(self, base_year=None):
        if base_year is None:
            base_year = date.today().year

        Term = self.env['enroll.term']

        for offset in range(4):
            academic_year = base_year + offset
            year_level = str(offset + 1)

            term_data = [
                {
                    'semester': '1',
                    'start_date': date(academic_year, 1, 4),
                    'end_date': date(academic_year, 5, 14),
                },
                {
                    'semester': '2',
                    'start_date': date(academic_year, 5, 14),
                    'end_date': date(academic_year, 12, 17),
                },
            ]

            for data in term_data:
                semester = data['semester']

                values = {
                    'name': (
                        f'Year {year_level} '
                        f'Semester {semester} '
                        f'({academic_year})'
                    ),
                    'code': f'Y{year_level}-S{semester}-{academic_year}',
                    'academic_year': academic_year,
                    'year_level': year_level,
                    'semester': semester,
                    'start_date': data['start_date'],
                    'end_date': data['end_date'],
                    'active': True,
                }

                existing = Term.search(
                    [
                        ('academic_year', '=', academic_year),
                        ('year_level', '=', year_level),
                        ('semester', '=', semester),
                    ],
                    limit=1,
                )

                if existing:
                    existing.write(values)
                else:
                    Term.create(values)