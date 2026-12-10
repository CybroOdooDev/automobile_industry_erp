# -*- coding: utf-8 -*-

{
    'name': 'Automobile  Sales & Delivery',
    'version': '20.0.1.0.0',
    'author': 'Cybrosys',
    'category': 'Sales/Sales',
    'summary': 'End-to-End Automobile Dealership ERP: Fleet Variants, Test Drive Odometer, Two-Step Trade-In, Job Card Customisation & Discount Approval, MO, Standalone PDI & RTO, Delivery',
    'description': """
            Automobile Dealership ERP (Standalone Module)
            =============================================
            - Single-screen Fleet Vehicle & dynamic Product Variant / Per-Variant Pricing sync
            - CRM Inquiry with Model, Variant, Customer Budget & Trade-In Expected Value
            - Test Drive Appointments on Demo Fleet Vehicles with Employee assignment, KM Limit & Odometer Logging
            - Two-Step Trade-In Evaluation (Trade Employee inspection -> Trade Inspector approval + Customer Accept/Reject Email)
            - Automated Job Card creation on Lead Won with Vehicle Customisation / Accessories, Discount Approval Gate & Quotation Creation
            - Automated Manufacturing Order fallback when vehicle stock is unavailable
            - Standalone PDI Checklist (Quality Team / Quality Inspector) & RTO Registration (Registration Group / Sales Manager)
            - Automated Customer Delivery Readiness Notification & Fleet Ownership Handover
            - Full chatter field tracking (tracking=True), post-submit edit locks & draft-only delete rules
                """,
    'license': 'LGPL-3',
    'depends': [
        'sale_crm',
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
        'data/crm_stage_data.xml',
        'data/pdi_default_data.xml',
        'report/trade_in_report.xml',
        'data/mail_template_data.xml',
        'views/trade_in_portal_templates.xml',
        'views/res_config_settings_views.xml',
        'views/fleet_vehicle_views.xml',
        'views/product_template_views.xml',
        'views/crm_lead_views.xml',
        'views/automobile_job_card_views.xml',
        'views/automobile_test_drive_views.xml',
        'views/automobile_trade_in_views.xml',
        'views/automobile_pdi_views.xml',
        'views/automobile_pdi_override_wizard_views.xml',
        'views/automobile_pdi_fail_wizard_views.xml',
        'views/automobile_rto_views.xml',
        'views/sale_order_views.xml',
        'views/stock_picking_views.xml',
        'views/automobile_sales_menus.xml',
    ],
    'demo': [
        'demo/demo_data.xml',
    ],
    'application': True,
    'installable': True,
}
