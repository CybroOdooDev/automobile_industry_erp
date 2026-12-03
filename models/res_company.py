# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    stock_allocation_strategy = fields.Selection(
        selection=[
            ('nearest', 'Nearest Showroom'),
            ('fifo', 'FIFO (Oldest Available Stock)'),
        ],
        string='Multi-Company Stock Allocation Strategy',
        default='nearest',
        required=True,
        help="Determines how vehicles are sourced from sister showrooms when out of stock locally.",
    )
    showroom_priority = fields.Integer(
        string='Showroom Priority',
        default=10,
        help="Fallback priority used when showroom coordinates are not configured.",
    )
    discount_approval_limit = fields.Float(
        string='Discount Approval Limit (%)',
        default=5.0,
        help="Minimum order/line discount percentage that triggers manager approval via Studio.",
    )
    token_percentage = fields.Float(
        string='Default Booking Token (%)',
        default=10.0,
        help="Default percentage of the vehicle sale price invoiced as booking token upon SO confirmation.",
    )
    lead_followup_days = fields.Integer(
        string='Lead Stagnation Follow-up (Days)',
        default=3,
        help="Days a lead can remain unchanged in Presentation/Test Drive before scheduling a follow-up activity.",
    )
    automobile_road_tax_product_id = fields.Many2one(
        'product.product',
        string='Default Road Tax Product',
        domain=[('type', '=', 'service')],
    )
    automobile_insurance_product_id = fields.Many2one(
        'product.product',
        string='Default Insurance Product',
        domain=[('type', '=', 'service')],
    )
    automobile_rto_charge_product_id = fields.Many2one(
        'product.product',
        string='Default RTO Registration Charge Product',
        domain=[('type', '=', 'service')],
    )
    automobile_trade_in_product_id = fields.Many2one(
        'product.product',
        string='Default Trade-In Credit Product',
        domain=[('type', '=', 'service')],
    )
    automobile_customization_team_id = fields.Many2one(
        'helpdesk.team',
        string='Vehicle Customization Helpdesk Team',
        check_company=True,
    )
    automobile_trade_in_inspector_id = fields.Many2one(
        'res.users',
        string='Default Trade-In Inspector',
        domain="[('share', '=', False)]",
    )
    automobile_manufacturing_company_id = fields.Many2one(
        'res.company',
        string='Vehicle Manufacturing Plant Company',
        help="Optional separate company hosting the Manufacturing Plant when vehicles are out of stock across all showrooms.",
    )
