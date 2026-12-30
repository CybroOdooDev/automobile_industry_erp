# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import UserError


class AutomobileServiceRepairJob(models.Model):
    """Service Plan job checklist row on a Repair Order for the Repair Employee."""

    _name = 'automobile.service.repair.job'
    _description = 'Repair Order Service Plan Job Line'
    _order = 'sequence, id'

    repair_id = fields.Many2one(
        'repair.order',
        string='Repair Order',
        required=True,
        ondelete='cascade',
        index=True,
        help='Repair Order executing this Service Plan job.',
    )
    company_id = fields.Many2one(
        related='repair_id.company_id',
        store=True,
    )
    service_line_id = fields.Many2one(
        'automobile.service.line',
        string='Job Card Line',
        ondelete='set null',
        help='Originating Service Job Card line.',
    )
    sequence = fields.Integer(
        default=10,
        help='Order in which the repair employee should perform the service job.',
    )
    name = fields.Char(
        string='Service Job',
        required=True,
        help='Service task from the selected Service Plan (e.g. Water Service, Underbody Wash, Oil Change).',
    )
    instructions = fields.Text(
        string='Instructions',
        help='Detailed instructions for the repair employee.',
    )
    assigned_employee_id = fields.Many2one(
        'hr.employee',
        string='Repair Employee',
        help='Workshop employee assigned to perform this service job.',
    )
    status = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('in_progress', 'In Progress'),
            ('done', 'Completed'),
            ('na', 'N/A'),
        ],
        string='Status',
        default='pending',
        required=True,
        help='Current completion status of this service plan job.',
    )
    is_completed = fields.Boolean(
        string='Completed',
        default=False,
        help='Check when this service job line is completed by the Repair Employee.',
    )
    notes = fields.Char(
        string='Completion Notes',
        help='Observations or findings recorded by the Repair Employee.',
    )
    completed_by_id = fields.Many2one(
        'res.users',
        string='Completed By',
        readonly=True,
        help='User who marked this service job completed.',
    )
    completed_date = fields.Datetime(
        string='Completed On',
        readonly=True,
        help='Timestamp when this service job was marked completed.',
    )

    def write(self, vals):
        updated = dict(vals)
        now = fields.Datetime.now()
        if 'is_completed' in updated and 'status' not in updated:
            updated['status'] = 'done' if updated['is_completed'] else 'pending'
        elif 'status' in updated and 'is_completed' not in updated:
            updated['is_completed'] = updated['status'] in ('done', 'na')
        if updated.get('is_completed'):
            updated.setdefault('completed_by_id', self.env.user.id)
            updated.setdefault('completed_date', now)
        elif 'is_completed' in updated and not updated['is_completed']:
            updated['completed_by_id'] = False
            updated['completed_date'] = False
        return super().write(updated)


class RepairOrder(models.Model):
    """Extend Repair Order for workshop service execution and Service Plan checklist completion."""

    _inherit = 'repair.order'

    automobile_service_job_card_id = fields.Many2one(
        'automobile.service.job.card',
        string='Service Job Card',
        copy=False,
        index=True,
        tracking=True,
        ondelete='set null',
        help='Service Job Card that owns this workshop repair order.',
    )
    service_work_scope = fields.Selection(
        selection=[
            ('initial', 'Initial Estimate'),
            ('additional', 'Additional Work'),
        ],
        string='Service Scope',
        default='initial',
        copy=False,
        help='Indicates whether this workshop repair order executes Initial Estimate or Additional Work lines.',
    )
    is_service_repair = fields.Boolean(
        string='Is Service Repair',
        compute='_compute_is_service_repair',
        store=True,
        help='True when linked to a Service Job Card; disables Sales Order creation to prevent double billing.',
    )
    repair_employee_id = fields.Many2one(
        'hr.employee',
        string='Repair Employee',
        tracking=True,
        help='Repair employee assigned by the Technician to execute the workshop repair or Service Plan jobs.',
    )
    service_job_line_ids = fields.One2many(
        'automobile.service.repair.job',
        'repair_id',
        string='Service Plan Jobs',
        help='Checklist of Service Plan instruction lines for the Repair Employee to mark complete.',
    )

    @api.depends('automobile_service_job_card_id')
    def _compute_is_service_repair(self):
        for repair in self:
            repair.is_service_repair = bool(repair.automobile_service_job_card_id)

    def action_create_sale_order(self):
        """Prevent double billing by blocking Sale Order creation on service repairs."""
        if self.filtered('is_service_repair'):
            raise UserError(self.env._(
                'Service repairs must be invoiced directly from the Repair Order or Service Job Card, not through a Sales Order.'
            ))
        return super().action_create_sale_order()

    def action_return_unused_parts(self):
        """Unreserve and cancel unused added part moves on an open service repair order."""
        self.ensure_one()
        if self.state in ('done', 'cancel'):
            raise UserError(self.env._('Cannot return unused parts on a completed or cancelled repair order.'))
        unused_moves = self.move_ids.filtered(
            lambda m: m.repair_line_type == 'add'
            and m.state not in ('done', 'cancel')
            and m.quantity < m.product_uom_qty
        )
        for move in unused_moves:
            if move.quantity <= 0.0:
                move._do_unreserve()
                move._action_cancel()
            else:
                move.product_uom_qty = move.quantity
        return True

    def action_repair_done(self):
        """Complete service repair orders after validating Service Plan Jobs and advance linked Job Cards."""
        service_repairs = self.filtered('automobile_service_job_card_id')
        for repair in service_repairs:
            incomplete_jobs = repair.service_job_line_ids.filtered(
                lambda j: j.status not in ('done', 'na') and not j.is_completed
            )
            if incomplete_jobs:
                raise UserError(self.env._(
                    'Complete all Service Plan Job lines on the "Service Plan Jobs" page before finishing Repair Order %s (%s).',
                    repair.name,
                    ', '.join(incomplete_jobs.mapped('name')),
                ))
        res = super().action_repair_done()
        done_service_repairs = service_repairs.filtered(lambda r: r.state == 'done')
        if done_service_repairs:
            done_service_repairs._sync_service_job_card_after_done()
        return res

    def _sync_service_job_card_after_done(self):
        """Mark linked technician task lines done and notify the owning Service Job Card."""
        ServiceLine = self.env['automobile.service.line'].sudo()
        linked_lines = ServiceLine.search([
            ('repair_order_id', 'in', self.ids),
            ('task_status', 'not in', ('done', 'cancelled')),
        ])
        now = fields.Datetime.now()
        for line in linked_lines:
            vals = {'task_status': 'done', 'completed_at': now}
            if line.started_at and not line.actual_hours:
                vals['actual_hours'] = round((now - line.started_at).total_seconds() / 3600.0, 2)
            line.with_context(automobile_service_skip_lock=True).write(vals)
        for job_card in self.mapped('automobile_service_job_card_id'):
            job_card.sudo()._on_repair_order_done()
