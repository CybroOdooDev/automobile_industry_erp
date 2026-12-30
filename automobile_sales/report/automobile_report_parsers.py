# -*- coding: utf-8 -*-

from odoo import api, models


class AutomobileReportBaseParser(models.AbstractModel):
    """Shared QWeb PDF parser returning structured report data to templates."""

    _name = 'report.automobile_sales.base_parser'
    _description = 'Automobile PDF Report Base Parser'

    _wizard_model = ''

    @api.model
    def _get_report_values(self, docids, data=None):
        """Return report values."""
        wizard_model = self._wizard_model
        wizards = self.env[wizard_model].browse(docids) if wizard_model and docids else self.env[wizard_model]
        report_data = dict(data or {})
        if not report_data.get('columns') and wizards:
            report_data = wizards[:1]._prepare_report_data()
        company_id = report_data.get('company_id')
        company = self.env['res.company'].browse(company_id).sudo() if company_id else self.env.company.sudo()
        return {
            'doc_ids': docids,
            'doc_model': wizard_model,
            'docs': wizards or self.env[wizard_model],
            'doc': wizards[:1],
            'company': company,
            'report_title': report_data.get('report_title', ''),
            'filter_summary': report_data.get('filter_summary', 'All records'),
            'filters': report_data.get('filters', []),
            'columns': report_data.get('columns', []),
            'display_rows': report_data.get('display_rows', []),
            'totals': report_data.get('totals', {}),
            'record_count': report_data.get('record_count', 0),
            'summary_notes': report_data.get('summary_notes', []),
            'generated_on': report_data.get('generated_on', ''),
            'data': report_data,
        }


class ReportAutomobileEnquiryPdf(models.AbstractModel):
    """QWeb PDF parser for Customer Enquiry Report."""

    _name = 'report.automobile_sales.report_automobile_enquiry'
    _inherit = ['report.automobile_sales.base_parser']
    _description = 'Customer Enquiry PDF Report Parser'
    _wizard_model = 'automobile.enquiry.report.wizard'


class ReportAutomobileJobCardPdf(models.AbstractModel):
    """QWeb PDF parser for Job Card Report."""

    _name = 'report.automobile_sales.report_automobile_job_card'
    _inherit = ['report.automobile_sales.base_parser']
    _description = 'Job Card PDF Report Parser'
    _wizard_model = 'automobile.job.card.report.wizard'


class ReportAutomobileTradeInPdf(models.AbstractModel):
    """QWeb PDF parser for Trade-In Report."""

    _name = 'report.automobile_sales.report_automobile_trade_in'
    _inherit = ['report.automobile_sales.base_parser']
    _description = 'Trade-In PDF Report Parser'
    _wizard_model = 'automobile.trade.in.report.wizard'


class ReportAutomobilePdiPdf(models.AbstractModel):
    """QWeb PDF parser for PDI Report."""

    _name = 'report.automobile_sales.report_automobile_pdi'
    _inherit = ['report.automobile_sales.base_parser']
    _description = 'PDI PDF Report Parser'
    _wizard_model = 'automobile.pdi.report.wizard'


class ReportAutomobileSaleOrderPdf(models.AbstractModel):
    """QWeb PDF parser for Sales Order Report."""

    _name = 'report.automobile_sales.report_automobile_sale_order'
    _inherit = ['report.automobile_sales.base_parser']
    _description = 'Sales Order PDF Report Parser'
    _wizard_model = 'automobile.sale.order.report.wizard'


class ReportAutomobileTestDrivePdf(models.AbstractModel):
    """QWeb PDF parser for Test Drive Report."""

    _name = 'report.automobile_sales.report_automobile_test_drive'
    _inherit = ['report.automobile_sales.base_parser']
    _description = 'Test Drive PDF Report Parser'
    _wizard_model = 'automobile.test.drive.report.wizard'
