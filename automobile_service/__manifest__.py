# -*- coding: utf-8 -*-

{
    'name': 'Automobile Service & Workshop',
    'version': '20.0.1.1.0',
    'author': 'Cybrosys',
    'category': 'Services/Automobile',
    'summary': 'After-Sales Vehicle Service Workflow Supporting Automobile Dealership',
    'description': """
Automobile Service & Workshop (Supporting Module)
=================================================
Supporting module for Automobile Sales & Delivery providing end-to-end
after-sales vehicle servicing inside the Automobile Dealership app:
- Service Appointments with Calendar Sync
- Vehicle Check-In Inspection (Odometer, Fuel, Checklist, Photos, Acknowledgement)
- Service Job Cards with Complaints, Labour & Parts Lines
- Internal Discount & High-Value Approval + Customer Per-Line Estimate Portal
- Repair Execution & Parts Stock Movements via Repair Orders
- Final Service Quality Check (QC) with Rework Loop
- Direct Repair Order Invoicing, Credit Release Gate & Service History
    """,
    'license': 'LGPL-3',
    'depends': [
        'automobile_sales',
        'repair',
        'fleet',
        'hr',
        'calendar',
        'stock',
        'account',
        'mail',
        'portal',
    ],
    'data': [
        'security/automobile_service_groups.xml',
        'security/ir.access.csv',
        'data/automobile_service_data.xml',
        'data/automobile_service_plan_data.xml',
        'data/automobile_service_inspection_template_data.xml',
        'data/mail_data.xml',
        'data/portal_data.xml',
        'wizard/automobile_service_appointment_reschedule_views.xml',
        'wizard/automobile_service_inspection_fail_views.xml',
        'wizard/automobile_service_inspection_reinspect_views.xml',
        'wizard/automobile_service_job_card_reject_views.xml',
        'wizard/automobile_service_job_card_credit_release_views.xml',
        'wizard/automobile_service_settings_views.xml',
        'views/automobile_service_plan_views.xml',
        'views/automobile_service_appointment_views.xml',
        'views/automobile_service_inspection_views.xml',
        'views/automobile_service_approval_views.xml',
        'views/automobile_service_job_card_views.xml',
        'views/automobile_service_job_card_templates.xml',
        'views/fleet_vehicle_model_views.xml',
        'views/fleet_vehicle_views.xml',
        'views/repair_order_views.xml',
        'views/res_config_settings_views.xml',
        'views/automobile_vehicle_hierarchy_views.xml',
        'report/automobile_service_report_views.xml',
        'views/automobile_service_menus.xml',
        'report/automobile_service_job_card_reports.xml',
        'report/automobile_service_inspection_reports.xml',
        'report/automobile_service_job_card_templates.xml',
        'report/automobile_vehicle_lifecycle_reports.xml',
        'report/automobile_vehicle_lifecycle_templates.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'automobile_service/static/src/hierarchy/vehicle_hierarchy.scss',
            'automobile_service/static/src/hierarchy/vehicle_hierarchy.js',
            'automobile_service/static/src/hierarchy/vehicle_hierarchy.xml',
        ],
    },
    'demo': [
        'data/automobile_service_demo.xml',
    ],
    'application': False,
    'installable': True,
}
