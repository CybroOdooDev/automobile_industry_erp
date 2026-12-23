# -*- coding: utf-8 -*-

{
    'name': 'Automobile  Sales & Delivery',
    'version': '20.0.1.0.1',
    'author': 'Cybrosys',
    'category': 'Sales/Sales',
    'summary': 'End-to-End Automobile Dealership ERP: Fleet Variants, Job Cards, Test Drive Odometer, Two-Step Trade-In, MO, Standalone PDI & RTO, Delivery',
    'description': """
            Automobile Dealership ERP (Standalone Module)
            =============================================
            - Single-screen Fleet Vehicle & dynamic Product Variant / Per-Variant Pricing sync
            - Standalone Vehicle Job Cards with Variant Selection, Customer Budget, Customisations, Discounts & Quotation Creation
            - Test Drive Appointments on Demo Fleet Vehicles linked to Job Cards with Employee assignment, KM Limit & Odometer Logging
            - Two-Step Trade-In Evaluation (Trade Employee inspection -> Trade Inspector approval + Customer Accept/Reject Email)
            - Automated Manufacturing Order fallback when vehicle stock is unavailable
            - Standalone PDI Checklist (Quality Team / Quality Inspector) & RTO Registration (Registration Group / Sales Manager)
            - Automated Customer Delivery Readiness Notification & Fleet Ownership Handover
            - Full chatter field tracking (tracking=True), post-submit edit locks & draft-only delete rules
                """,
    'license': 'LGPL-3',
    'depends': [
        'crm',
        'sale_management',
        'sale_stock',
        'purchase_stock',
        'repair',
        'fleet',
        'hr',
        'calendar',
        'mail',
        'portal',
    ],
    'data': [
        'security/res_groups.xml',
        'security/ir.access.csv',
        'data/ir_sequence_data.xml',
        'data/fleet_data.xml',
        'data/service_product_data.xml',
        'data/pdi_default_data.xml',
        'report/trade_in_report.xml',
        'report/automobile_report_actions.xml',
        'report/automobile_report_templates.xml',
        'data/mail_template_data.xml',
        'views/trade_in_portal_templates.xml',
        'views/quotation_portal_templates.xml',
        'views/insurance_portal_templates.xml',
        'views/test_drive_portal_templates.xml',
        'views/res_config_settings_views.xml',
        'views/res_partner_views.xml',
        'views/fleet_vehicle_views.xml',
        'views/product_template_views.xml',
        'views/automobile_job_card_views.xml',
        'views/automobile_insurance_views.xml',
        'views/automobile_insurance_policy_views.xml',
        'views/automobile_test_drive_views.xml',
        'views/crm_lead_views.xml',
        'views/automobile_trade_in_views.xml',
        'views/automobile_pdi_views.xml',
        'wizard/automobile_pdi_override_wizard_views.xml',
        'wizard/automobile_pdi_fail_wizard_views.xml',
        'wizard/automobile_quotation_reject_wizard_views.xml',
        'wizard/automobile_trade_in_reject_wizard_views.xml',
        'wizard/sale_make_invoice_advance_views.xml',
        'wizard/automobile_insurance_reapply_wizard_views.xml',
        'wizard/automobile_insurance_reject_wizard_views.xml',
        'wizard/automobile_sale_cancel_wizard_views.xml',
        'wizard/automobile_enquiry_report_wizard_views.xml',
        'wizard/automobile_job_card_report_wizard_views.xml',
        'wizard/automobile_trade_in_report_wizard_views.xml',
        'wizard/automobile_pdi_report_wizard_views.xml',
        'wizard/automobile_sale_order_report_wizard_views.xml',
        'wizard/automobile_test_drive_report_wizard_views.xml',
        'wizard/automobile_stock_move_serial_wizard_views.xml',
        'views/automobile_rto_views.xml',
        'views/automobile_fancy_number_views.xml',
        'views/automobile_license_plate_views.xml',
        'views/automobile_rc_book_views.xml',
        'views/sale_order_views.xml',
        'views/stock_picking_views.xml',
        'views/automobile_pdi_line_views.xml',
        'views/automobile_dashboard_views.xml',
        'views/automobile_sales_menus.xml',

    ],
    'demo': [
        'data/demo_data.xml',
        'demo/demo_users_and_partners.xml',
        'demo/demo_catalog.xml',
        'demo/demo_workflow.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'automobile_sales/static/src/js/xlsx_report_handler.js',
            'automobile_sales/static/src/dashboard/*',
        ],
    },
    'application': True,
    'installable': True,
}
