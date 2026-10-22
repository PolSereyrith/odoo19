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
            all_lines = student.score_ids.mapped('subject_score_ids')

            # A graded makeup attempt replaces the original attempt for the same
            # subject code. If no graded makeup score exists, keep the original.
            makeup_by_code = {}
            for line in all_lines.filtered(
                lambda item: item.subject_id.is_makeup
            ):
                code = line.subject_code or ''
                if code and (code not in makeup_by_code or line.id > makeup_by_code[code].id):
                    makeup_by_code[code] = line

            hidden_codes = set(makeup_by_code)
            selected = all_lines.filtered(
                lambda item: not item.subject_id.is_makeup
                and (item.subject_code or '') not in hidden_codes
            )
            selected |= all_lines.filtered(
                lambda item: item.subject_id.is_makeup
                and makeup_by_code.get(item.subject_code or '') == item
            )
            selected = selected.sorted(key=lambda line: (line.term_name or '', line.subject_code or '', line.id))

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
                    'points': score / 100 * 4 if line.is_graded and score is not False else False,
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
                    'gpa': average / 100 * 4 if average is not False else False,
                })

            overall_average = sum(all_valid_scores) / len(all_valid_scores) if all_valid_scores else False
            transcript_data[student.id] = {
                'terms': terms,
                'average_score': overall_average,
                'gpa': overall_average / 100 * 4 if overall_average is not False else False,
            }

        return {
            'doc_ids': students.ids,
            'doc_model': 'school.student',
            'docs': students,
            'transcript_data': transcript_data,
        }
