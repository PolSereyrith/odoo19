from collections import defaultdict

from odoo import api, models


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
            all_valid_scores = []

            for line in all_lines:
                term = line.term_name or 'Unspecified Term'
                credit = line.credit or 0.0

                if line.is_graded:
                    total_graded_credits += credit

                    if (
                        line.score is not False
                        and line.score is not None
                    ):
                        all_valid_scores.append(line.score)

                        if line.score >= 60:
                            total_earned_credits += credit

                grouped_lines[term].append({
                    'code': line.subject_code or '',
                    'name': line.subject_name or '',
                    'credit': credit,
                    'score': line.score,
                    'grade': line.grade,
                    'points': (
                        line.score / 100 * 4
                        if (
                            line.is_graded
                            and line.score is not False
                            and line.score is not None
                        )
                        else False
                    ),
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

                term_earned_credits = sum(
                    line['credit']
                    for line in graded_lines
                    if (
                        line['score'] is not False
                        and line['score'] is not None
                        and line['score'] >= 60
                    )
                )

                term_valid_scores = [
                    line['score']
                    for line in graded_lines
                    if (
                        line ['score'] is not False
                        and line['score'] is not None
                    )
                ]

                term_average_score = (
                    sum(term_valid_scores) / len(term_valid_scores)
                    if term_valid_scores else False
                )

                terms.append({
                    'name': term_name,
                    'lines': term_lines,
                    'graded_credits': term_credits,
                    'earned_credits': term_earned_credits,
                    'average_score': term_average_score,
                    'gpa': (
                        term_average_score / 100 * 4
                        if term_average_score is not False
                        else False
                    ),
                })

            overall_average_score = (
                sum(all_valid_scores) / len(all_valid_scores)
                if all_valid_scores else False
            )

            transcript_data[student.id] = {
                'terms': terms,
                'graded_credits': total_graded_credits,
                'earned_credits': total_earned_credits,
                'average_score': overall_average_score,
                'gpa': (
                    overall_average_score / 100 * 4
                    if overall_average_score is not False
                    else False
                ),
            }

        return {
            'doc_ids': students.ids,
            'doc_model': 'school.student',
            'docs': students,
            'transcript_data': transcript_data,
        }