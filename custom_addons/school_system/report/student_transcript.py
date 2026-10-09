from collections import defaultdict

from odoo import api, models

GRADE_POINTS = {
    'A': 4.0,
    'B': 3.0,
    'C': 2.0,
    'D': 1.0,
    'F': 0.0,
}

class StudentTranscriptReport(models.AbstractModel):
    _name = 'report.school_system.report_student_transcript'
    _description = 'Student Academic Transcript'

    @api.model
    def _get_report_values(self, docids, data=None):
        students = self.env['school.student'].browse(docids)
        transcript_data = {}

        for student in students:
            all_lines = student.score_ids.mapped(
                'subject_score_ids'
            ).sorted(
                key=lambda line: (
                    line.term_name or '',
                    line.subject_code or '',
                )
            )

            grouped_lines = defaultdict(list)

            total_graded_credits = 0.0
            total_earned_credits = 0.0
            total_quality_points = 0.0

            for line in all_lines:
                term = line.term_name or 'Unspecified Term'
                credit = line.credit or 0.0
                grade = line.grade
                points = GRADE_POINTS.get(grade, 0.0) if grade else False

                if line.is_graded:
                    total_graded_credits += credit
                    total_quality_points += credit * (points or 0.0)

                    if line.score >= 60:
                        total_earned_credits += credit

                grouped_lines[term].append({
                    'code': line.subject_code or '',
                    'name': line.subject_name or '',
                    'credit': credit,
                    'score': line.score,
                    'grade': grade,
                    'points': points,
                    'remarks': line.remarks or '',
                    'is_graded': line.is_graded,
                })

            terms = []

            for term_name, term_lines in grouped_lines.items():
                graded_lines = [
                    line for line in term_lines
                    if line['is_graded']
                ]

                term_credits = sum(
                    line['credit'] for line in graded_lines
                )

                term_quality_points = sum(
                    line['credit'] * GRADE_POINTS.get(
                        line['grade'], 0.0
                    )
                    for line in graded_lines
                )

                term_earned_credits = sum(
                    line['credit']
                    for line in graded_lines
                    if line['score'] >= 60
                )

                terms.append({
                    'name': term_name,
                    'lines': term_lines,
                    'graded_credits': term_credits,
                    'earned_credits': term_earned_credits,
                    'gpa': (
                        term_quality_points / term_credits
                        if term_credits else False
                    ),
                })

            transcript_data[student.id] = {
                'terms': terms,
                'graded_credits': total_graded_credits,
                'earned_credits': total_earned_credits,
                'gpa': (
                    total_quality_points / total_graded_credits
                    if total_graded_credits else False
                ),
            }

        return {
            'doc_ids': students.ids,
            'doc_model': 'school.student',
            'docs': students,
            'transcript_data': transcript_data,
        }