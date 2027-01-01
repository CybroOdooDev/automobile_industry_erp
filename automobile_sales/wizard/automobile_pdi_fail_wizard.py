# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


class AutomobilePdiFailWizard(models.TransientModel):
    """PDI Failure Disposition Wizard (Repair, Vendor Return or Re-PDI) model."""

    _name = 'automobile.pdi.fail.wizard'
    _description = 'PDI Failure Disposition Wizard (Repair, Vendor Return or Re-PDI)'

    pdi_id = fields.Many2one(
        'automobile.pdi',
        string='PDI Record',
        required=True,
        readonly=True,
        ondelete='cascade',
    )
    disposition = fields.Selection(
        selection=[
            ('repair', 'Repair Vehicle'),
            ('vendor_return', 'Return Vehicle to Purchase Vendor'),
            ('re_pdi', 'Re-PDI Inspection'),
        ],
        string='Disposition Action',
        required=True,
        default='repair',
        help='Select how to handle the failed vehicle: Repair Vehicle creates a Repair Order, Return to Purchase Vendor creates a vendor return (and optional replacement PO), or Re-PDI schedules a fresh inspection.',
    )
    failure_reason = fields.Text(
        string='Failure / Return Reason',
        required=True,
        help='Explain why the PDI inspection failed and the chosen disposition.',
    )
    repair_user_id = fields.Many2one(
        'res.users',
        string='Service Manager',
        domain=lambda self: self.env['repair.order']._get_service_manager_domain(),
        default=lambda self: self.env['repair.order'].sudo()._get_service_managers()[:1],
        help='Service Manager who will receive the Repair Order and assign a Service Employee.',
    )
    repair_notes = fields.Text(
        string='Repair Instructions',
        help='Describe the repairs required; copied into the generated Repair Order notes.',
    )
    re_pdi_employee_mode = fields.Selection(
        selection=[
            ('same', 'Same Inspection Employee'),
            ('new', 'New Inspection Employee'),
        ],
        string='Re-PDI Employee Option',
        default='same',
        help='Choose whether to assign the follow-up Re-PDI inspection to the same employee or select a different one.',
    )
    re_pdi_user_id = fields.Many2one(
        'res.users',
        string='Inspection Employee',
        domain=lambda self: self.env['automobile.pdi']._get_quality_team_domain(),
    )
    re_pdi_deadline = fields.Datetime(
        string='New Inspection Deadline',
        default=lambda self: fields.Datetime.now() + timedelta(days=1),
        help='Target completion date and time for the scheduled Re-PDI inspection.',
    )
    re_pdi_checklist_mode = fields.Selection(
        selection=[
            ('failed_only', 'Failed Checklist Items Only'),
            ('all_items', 'All Checklist Items'),
        ],
        string='Re-PDI Checklist Items',
        default='failed_only',
        help='Choose whether the follow-up Re-PDI copies only failed checklist items or all checklist items.',
    )

    source_picking_id = fields.Many2one(
        'stock.picking',
        string='Original Purchase Receipt',
        domain="[('picking_type_code', '=', 'incoming'), ('state', '=', 'done')]",
        help='Incoming receipt from which this VIN was originally received; used to generate the vendor return picking.',
    )
    vendor_id = fields.Many2one(
        'res.partner',
        string='Purchase Vendor',
    )
    replacement_in_stock = fields.Boolean(
        string='Replacement Available In Stock',
        compute='_compute_replacement_in_stock',
        help='Indicates whether another unallocated Showroom Stock unit of the same variant is available instead of ordering a replacement.',
    )

    @api.model
    def default_get(self, fields_list):
        """Populate default field values from context and related records."""
        vals = super().default_get(fields_list)
        pdi_id = vals.get('pdi_id') or self.env.context.get('default_pdi_id')
        if pdi_id:
            pdi = self.env['automobile.pdi'].browse(pdi_id)
            if pdi.exists():
                src_picking, vendor = pdi._find_vendor_source_for_product()
                if src_picking and 'source_picking_id' in fields_list:
                    vals['source_picking_id'] = src_picking.id
                if vendor and 'vendor_id' in fields_list:
                    vals['vendor_id'] = vendor.id
                if 'repair_user_id' in fields_list and not vals.get('repair_user_id'):
                    svc_mgr = self.env['repair.order'].sudo()._get_service_managers()[:1]
                    if svc_mgr:
                        vals['repair_user_id'] = svc_mgr.id
                if 're_pdi_user_id' in fields_list and pdi.quality_user_id:
                    vals['re_pdi_user_id'] = pdi.quality_user_id.id
        return vals

    @api.onchange('disposition', 're_pdi_employee_mode')
    def _onchange_re_pdi_employee_mode(self):
        """Update dependent fields when re pdi employee mode changes."""
        for wiz in self:
            if wiz.disposition == 're_pdi':
                if wiz.re_pdi_employee_mode == 'same':
                    wiz.re_pdi_user_id = wiz.pdi_id.quality_user_id
                elif wiz.re_pdi_user_id == wiz.pdi_id.quality_user_id:
                    wiz.re_pdi_user_id = False

    @api.onchange('source_picking_id')
    def _onchange_source_picking_id(self):
        """Update dependent fields when source picking changes."""
        for wiz in self:
            if wiz.source_picking_id and not wiz.vendor_id:
                wiz.vendor_id = (
                    wiz.source_picking_id.partner_id
                    or (wiz.source_picking_id.purchase_id.partner_id if wiz.source_picking_id.purchase_id else False)
                )

    @api.depends('pdi_id', 'disposition')
    def _compute_replacement_in_stock(self):
        """Compute replacement in stock."""
        for wiz in self:
            if not wiz.pdi_id or wiz.disposition != 'vendor_return':
                wiz.replacement_in_stock = False
                continue
            so_picking = wiz.pdi_id.picking_id or wiz.pdi_id.sale_order_id.picking_ids.filtered(
                lambda pk: pk.picking_type_code == 'outgoing' and pk.state not in ('done', 'cancel')
            )[:1]
            wiz.replacement_in_stock = wiz.pdi_id._has_other_stock_for_replacement(so_picking)

    def action_confirm_fail(self):
        """Execute workflow action: confirm fail."""
        self.ensure_one()
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can mark PDI as Failed and assign a disposition.'))
        reason = (self.failure_reason or '').strip()
        if not reason:
            raise UserError(_('Please provide the failure reason.'))
        if self.disposition == 'repair' and not self.repair_user_id:
            svc_mgr = self.env['repair.order'].sudo()._get_service_managers()[:1]
            if not svc_mgr:
                raise UserError(_('Please select a Service Manager for the Repair Order.'))
        re_pdi_user = False
        if self.disposition == 're_pdi':
            re_pdi_user = (
                self.pdi_id.quality_user_id
                if self.re_pdi_employee_mode == 'same'
                else self.re_pdi_user_id
            )
            if not re_pdi_user:
                raise UserError(_('Please select an Inspection Employee for the Re-PDI attempt.'))
            if not self.re_pdi_deadline:
                raise UserError(_('Please set a New Inspection Deadline for the Re-PDI attempt.'))
            if self.re_pdi_deadline <= fields.Datetime.now() and not self.env.user.has_group('base.group_system'):
                raise UserError(_('New Inspection Deadline must be in the future.'))
        self.pdi_id._apply_failure_disposition(
            disposition=self.disposition,
            reason=reason,
            repair_user=self.repair_user_id,
            repair_notes=self.repair_notes or '',
            source_picking=self.source_picking_id,
            vendor=self.vendor_id,
            re_pdi_user=re_pdi_user,
            re_pdi_deadline=self.re_pdi_deadline,
            re_pdi_checklist_mode=self.re_pdi_checklist_mode or 'failed_only',
        )
        return {'type': 'ir.actions.act_window_close'}
