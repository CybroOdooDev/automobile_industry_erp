# -*- coding: utf-8 -*-

import json

from odoo import http
from odoo.http import  request
from odoo.http.stream import content_disposition
from odoo.http.dispatcher import serialize_exception
from odoo.tools import html_escape


class AutomobileXlsxReportController(http.Controller):
    """HTTP controller for streaming Excel (.xlsx) dealership reports."""

    @http.route('/automobile_sales/xlsx_reports', type='http', auth='user', methods=['POST'], csrf=True)
    def get_report_xlsx(self, model, options, output_format, report_name, **kwargs):
        """Render and download an Excel report for the requested wizard model."""
        uid = request.session.uid
        if model not in request.env or not model.startswith('automobile.'):
            return request.not_found()
        report_obj = request.env[model].with_user(uid)
        if not hasattr(report_obj, 'get_xlsx_report'):
            return request.not_found()
        parsed_options = json.loads(options)
        token = kwargs.get('token') or 'dummy-because-api-expects-one'
        try:
            if output_format == 'xlsx':
                filename = f"{report_name}.xlsx"
                response = request.make_response(
                    None,
                    headers=[
                        (
                            'Content-Type',
                            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        ),
                        ('Content-Disposition', content_disposition(filename)),
                    ],
                )
                report_obj.get_xlsx_report(parsed_options, response)
                response.set_cookie('fileToken', token)
                return response
            return request.not_found()
        except Exception as err:
            se = serialize_exception(err)
            error = {
                'code': 200,
                'message': 'Odoo Server Error',
                'data': se,
            }
            return request.make_response(html_escape(json.dumps(error)), status=500)
