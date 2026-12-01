import io

from odoo import _
from odoo.exceptions import AccessError, UserError
from odoo.http import Controller, content_disposition, request, route


class SchoolSupplyRequestReportController(Controller):

    @route(
        '/school_requests/report/xlsx',
        type='http',
        auth='user',
        methods=['GET'],
        readonly=True,
    )
    def export_supply_request_report(self, ids=None):
        import xlsxwriter

        try:
            requested_ids = [int(value) for value in (ids or '').split(',') if value]
        except ValueError as error:
            raise UserError(_('The report export contains invalid record IDs.')) from error
        if not requested_ids or any(record_id <= 0 for record_id in requested_ids):
            raise UserError(_('Select at least one report row to export.'))
        if len(requested_ids) > 10000:
            raise UserError(_('Export no more than 10,000 rows at a time.'))

        report_model = request.env['school.supply.request.report']
        records = report_model.search([('id', 'in', requested_ids)])
        if set(records.ids) != set(requested_ids):
            raise AccessError(_('You cannot export one or more selected report rows.'))

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        worksheet = workbook.add_worksheet(_('Supply Requests')[:31])
        header_format = workbook.add_format({
            'bold': True,
            'bg_color': '#D9EAF7',
            'border': 1,
        })
        headers = [
            _('Request'), _('Request Date'), _('Needed By'), _('Student'),
            _('Class'), _('Product'), _('Unit'), _('Quantity'), _('Status'),
        ]
        worksheet.write_row(0, 0, headers, header_format)
        worksheet.freeze_panes(1, 0)
        for row_number, record in enumerate(records, start=1):
            values = [
                record.request_id.display_name,
                str(record.request_date or ''),
                str(record.needed_date or ''),
                record.student_id.display_name,
                record.classroom_id.display_name,
                record.product_id.display_name,
                record.uom_id.display_name,
                record.quantity,
                dict(record._fields['state'].selection).get(record.state, ''),
            ]
            for column, value in enumerate(values):
                if isinstance(value, (int, float)):
                    worksheet.write_number(row_number, column, value)
                else:
                    worksheet.write_string(row_number, column, str(value or ''))
        worksheet.autofilter(0, 0, len(records), len(headers) - 1)
        worksheet.set_column(0, 0, 20)
        worksheet.set_column(1, 2, 14)
        worksheet.set_column(3, 5, 28)
        worksheet.set_column(6, 8, 18)
        workbook.close()
        output.seek(0)
        return request.make_response(
            output.getvalue(),
            headers=[
                (
                    'Content-Type',
                    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                ),
                (
                    'Content-Disposition',
                    content_disposition('school_supply_request_analysis.xlsx'),
                ),
            ],
        )
