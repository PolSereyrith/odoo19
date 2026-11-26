from collections import defaultdict

from odoo import api, models

from ..models.score import select_effective_subject_attempts


class StudentTranscriptReport(models.AbstractModel):
    _name = 'report.school_system.report_student_transcript'
    _description = 'Student Academic Transcript'

    @api.model
    def _get_report_values(self, docids, data=None):
        students = self.env['school.student'].browse(docids)
        transcript_data = {}

        for student in students:
            all_lines = student.score_ids.mapped('subject_score_ids')
            selected = select_effective_subject_attempts(all_lines).sorted(
                key=lambda line: (line.term_name or '', line.subject_code or '', line.id)
            )

            grouped_lines = defaultdict(list)
            all_valid_scores = []
            for line in selected:
                term = line.term_name or 'Unspecified Term'
                score = line.score if line.score is not False and line.score is not None else False
                if line.is_graded and score is not False:
                    all_valid_scores.append(score)
                grouped_lines[term].append({
                    'code': line.subject_code or '',
                    'name': line.subject_name or '',
                    'score': score,
                    'grade': line.grade,
                    'points': line.grade_points if line.is_graded and score is not False else False,
                    'remarks': line.remarks or '',
                    'is_graded': line.is_graded,
                    'is_makeup': line.subject_id.is_makeup,
                })

            terms = []
            for term_name, term_lines in grouped_lines.items():
                graded_scores = [line['score'] for line in term_lines if line['is_graded'] and line['score'] is not False]
                average = sum(graded_scores) / len(graded_scores) if graded_scores else False
                terms.append({
                    'name': term_name,
                    'lines': term_lines,
                    'average_score': average,
                    'gpa': (sum(line['points'] for line in term_lines if line['points'] is not False) / len([line for line in term_lines if line['points'] is not False])) if any(line['points'] is not False for line in term_lines) else False,
                })

            overall_average = sum(all_valid_scores) / len(all_valid_scores) if all_valid_scores else False
            transcript_data[student.id] = {
                'terms': terms,
                'average_score': overall_average,
                'gpa': (sum(line.grade_points for line in selected if line.is_graded and line.score is not False and line.score is not None) / len([line for line in selected if line.is_graded and line.score is not False and line.score is not None])) if any(line.is_graded and line.score is not False and line.score is not None for line in selected) else False,
            }

        return {
            'doc_ids': students.ids,
            'doc_model': 'school.student',
            'docs': students,
            'transcript_data': transcript_data,
        }
