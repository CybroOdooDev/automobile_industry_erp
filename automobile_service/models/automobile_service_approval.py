# -*- coding: utf-8 -*-

from odoo import fields, models


class AutomobileServiceApproval(models.Model):
    """Audit log for internal and customer approvals on a Service Job Card."""

    _name = 'automobile.service.approval'
    _description = 'Service Job Card Approval History'
    _order = 'id desc'

    job_card_id = fields.Many2one(
        'automobile.service.job.card',
        string='Service Job Card',
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(
        related='job_card_id.company_id',
        store=True,
    )
    currency_id = fields.Many2one(
        related='job_card_id.currency_id',
        store=True,
    )
    approval_scope = fields.Selection(
        selection=[
            ('internal_discount', 'Internal Discount Approval'),
            ('high_value', 'High-Value Estimate Approval'),
            ('estimate', 'Customer Estimate Approval'),
            ('additional_work', 'Customer Additional Work Approval'),
            ('credit_release', 'Manager Credit Release'),
        ],
        string='Approval Scope',
        required=True,
        help='Category of internal, customer, or credit release approval logged by this entry.',
    )
    state = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('approved', 'Approved'),
            ('partially_approved', 'Partially Approved'),
            ('rejected', 'Rejected'),
        ],
        string='Decision',
        default='pending',
        required=True,
        help='Recorded outcome of the approval request.',
    )
    requested_by_id = fields.Many2one(
        'res.users',
        string='Requested By',
        default=lambda self: self.env.user,
    )
    requested_date = fields.Datetime(
        string='Requested On',
        default=fields.Datetime.now,
    )
    approver_user_id = fields.Many2one(
        'res.users',
        string='Approver (Internal)',
        help='Service Manager who approved or rejected an internal limit or credit release.',
    )
    approver_partner_id = fields.Many2one(
        'res.partner',
        string='Approver (Customer)',
        help='Customer partner associated with a portal or advisor-recorded estimate decision.',
    )
    decision_date = fields.Datetime(string='Decision Date')
    decision_source = fields.Selection(
        selection=[
            ('backend', 'Backend'),
            ('portal', 'Customer Portal'),
        ],
        string='Source',
        default='backend',
        help='Indicates whether the decision came from the customer portal or backend.',
    )
    revision_number = fields.Integer(string='Revision #', default=1, help='Estimate revision number at the time of this decision.')
    amount_snapshot = fields.Monetary(
        string='Amount Snapshot',
        currency_field='currency_id',
        help='Monetary total covered by this approval record at the time of request or decision.',
    )
    line_ids = fields.Many2many(
        'automobile.service.line',
        'automobile_service_approval_line_rel',
        'approval_id',
        'line_id',
        string='Covered Lines',
        help='Service Job Card lines included in this approval snapshot.',
    )
    reason = fields.Text(string='Notes / Reason', help='Customer instructions, rejection reason, or credit release justification.')
