# Part of Odoo. See LICENSE file for full copyright and licensing details.

{
    'name': 'Automobile Sales Management',
    'version': '20.0.1.0.0',
    'author':'Cybrosys Techno Solutionsss',
    'category': 'Sales/Sales',
    'summary': 'Automobile Industry ERP Sales Flow: CRM, Test Drive, Trade-In, Studio Approval, Inter-Company/MO Allocation, Customization Repair, PDI & RTO',
    'description': """
Automobile Industry ERP - Sales Module Flow
===========================================
Implements the end-to-end automobile dealership sales workflow in Odoo 20:
- CRM Inquiry capture, vehicle interest & optional customization requirements
- Post-test-drive lead stagnation auto-activities and urgent team member escalation
- Structured Sales Orders: Ex-Showroom Vehicle, Road Tax, Insurance, RTO Charges, and Customization section
- Pricelist & Festival Offer support with auto-configured Studio Discount Approval
- Trade-In vehicle evaluation via To-Do tasks with inspection document uploads
- Customer RTO ID proof validation gate & percentage Token Amount down-payment invoicing
- Multi-company vehicle allocation (Nearest Showroom or FIFO) with Inter-Company PO/SO & Manufacturing Order fallback
- Workshop customization workflow (Helpdesk Ticket -> Repair Order) gating PDI email notification
- Automatic PDI readiness email, PDI appointment & inspection checklist, RTO registration & delivery gate
- Role-based security extending standard Odoo Sales, Helpdesk, Repair, Stock & To-Do groups
    """,
    'author': 'Cybrosys',
    'license': 'LGPL-3',
    'depends': [
        'sale_crm',
        'sale_management',
        'sale_stock',
        'sale_mrp',
        'sale_loyalty',
        'project_todo',
        'base_automation',
        'base_geolocalize',
        'repair',
        'sale_commission',
        'appointment_crm',
        'sale_purchase_stock_inter_company_rules',
        'web_studio',
        'helpdesk_repair',
        'helpdesk_sale',
    ],
    'data': [
        'security/res_groups.xml',
        'security/ir.access.csv',
        'data/crm_stage_data.xml',
        'data/mail_template_data.xml',
        'data/studio_approval_data.xml',
        'data/automation_data.xml',
        'views/res_config_settings_views.xml',
        'views/res_partner_views.xml',
        'views/product_template_views.xml',
        'views/crm_lead_views.xml',
        'views/sale_order_views.xml',
        'views/stock_picking_views.xml',
        'views/repair_order_views.xml',
        'views/project_task_views.xml',
        'views/automobile_trade_in_views.xml',
        'views/automobile_sales_menus.xml',
        'views/calender_event_views.xml',
    ],
    'application': True,
    'installable': True,
}
