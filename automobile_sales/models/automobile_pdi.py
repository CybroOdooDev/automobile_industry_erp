# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError


class AutomobilePdiTemplate(models.Model):
    _name = 'automobile.pdi.template'
    _description = 'Standard PDI Checklist Item Template'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    name = fields.Char(string='Check Item', required=True)
    active = fields.Boolean(default=True)


class AutomobilePdi(models.Model):
    _name = 'automobile.pdi'
    _description = 'Vehicle Pre-Delivery Inspection (PDI)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='PDI Reference',
        required=True,
        copy=False,
        default=lambda self: _('New'),
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=True,
        ondelete='cascade',
        tracking=True,
    )
    picking_id = fields.Many2one(
        'stock.picking',
        string='Delivery Order',
        copy=False,
        tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        related='sale_order_id.partner_id',
        string='Customer',
        store=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle (VIN)',
        tracking=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        related='sale_order_id.vehicle_product_id',
        string='Vehicle Variant',
        store=True,
    )
    quality_user_id = fields.Many2one(
        'res.users',
        string='Quality Team Member',
        default=lambda self: self.env.user,
        tracking=True,
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Quality Inspector',
        tracking=True,
    )
    inspection_date = fields.Datetime(
        string='Inspection Date',
        default=fields.Datetime.now,
        tracking=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('in_progress', 'In Progress'),
            ('submitted', 'Submitted to Quality Inspector'),
            ('passed', 'PDI Passed'),
            ('failed', 'PDI Failed'),
        ],
        string='PDI Status',
        default='draft',
        required=True,
        tracking=True,
    )
    line_ids = fields.One2many(
        'automobile.pdi.line',
        'pdi_id',
        string='Checklist Items',
    )
    notes = fields.Text(string='Inspection Notes', tracking=True)
    override_reason = fields.Text(
        string='Failed Check Override Reason',
        readonly=True,
        copy=False,
        tracking=True,
    )
    overridden_by_id = fields.Many2one(
        'res.users',
        string='Overridden By',
        readonly=True,
        copy=False,
        tracking=True,
    )
    override_date = fields.Datetime(
        string='Override Date & Time',
        readonly=True,
        copy=False,
        tracking=True,
    )
    attempt_number = fields.Integer(
        string='Attempt #',
        default=1,
        readonly=True,
        copy=False,
        tracking=True,
    )
    previous_pdi_id = fields.Many2one(
        'automobile.pdi',
        string='Previous Failed PDI',
        readonly=True,
        copy=False,
        tracking=True,
    )
    failure_disposition = fields.Selection(
        selection=[
            ('repair', 'Repair Vehicle'),
            ('vendor_return', 'Return Vehicle to Purchase Vendor'),
        ],
        string='Failure Disposition',
        readonly=True,
        copy=False,
        tracking=True,
    )
    failure_reason = fields.Text(
        string='Failure / Return Reason',
        readonly=True,
        copy=False,
        tracking=True,
    )
    repair_order_id = fields.Many2one(
        'repair.order',
        string='Repair Order',
        readonly=True,
        copy=False,
        tracking=True,
    )
    return_picking_id = fields.Many2one(
        'stock.picking',
        string='Vendor Return Picking',
        readonly=True,
        copy=False,
        tracking=True,
    )
    replacement_po_id = fields.Many2one(
        'purchase.order',
        string='Replacement Purchase Order',
        readonly=True,
        copy=False,
        tracking=True,
    )
    pdi_result_email_sent = fields.Boolean(
        string='PDI Result Email Sent',
        copy=False,
        tracking=True,
    )
    is_editable = fields.Boolean(compute='_compute_is_editable')

    def _compute_is_editable(self):
        is_inspector = self.env.user.has_group('automobile_sales.group_quality_inspector')
        for rec in self:
            if rec.state in ('passed', 'failed'):
                rec.is_editable = False
            else:
                rec.is_editable = is_inspector or rec.state in ('draft', 'in_progress')

    @api.model_create_multi
    def create(self, vals_list):
        Templates = self.env['automobile.pdi.template'].sudo().search([('active', '=', True)])
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.pdi') or _('New')
            if not vals.get('line_ids') and Templates:
                vals['line_ids'] = [
                    Command.create({'sequence': t.sequence, 'name': t.name, 'status': 'pending'})
                    for t in Templates
                ]
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.context.get('skip_state_lock'):
            if self.filtered(lambda p: p.state in ('passed', 'failed')):
                raise AccessError(_(
                    'Completed or Failed PDI inspection records are preserved for audit and cannot be modified.'
                ))
            if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
                locked = self.filtered(lambda p: p.state == 'submitted')
                if locked:
                    raise AccessError(_(
                        'PDI %s is locked after submission. Only a Quality Inspector can edit it (all edits are tracked).',
                        ', '.join(locked.mapped('name')),
                    ))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('PDI records cannot be deleted when not in Draft state.'))

    def action_start_inspection(self):
        if not self.env.user.has_group('automobile_sales.group_quality_team'):
            raise AccessError(_('Only Quality Team members can start PDI inspection.'))
        for rec in self:
            rec.with_context(skip_state_lock=True).write({
                'state': 'in_progress',
                'quality_user_id': self.env.user.id,
            })
        return True

    def action_submit_pdi(self):
        if not self.env.user.has_group('automobile_sales.group_quality_team'):
            raise AccessError(_('Only Quality Team members can submit PDI checklists.'))
        for rec in self:
            if rec.state not in ('draft', 'in_progress'):
                raise UserError(_('Only Draft or In Progress PDI checks can be submitted.'))
            if not rec.line_ids:
                raise UserError(_('Cannot submit PDI %s without checklist items.', rec.name))
            incomplete_lines = rec.line_ids.filtered(lambda l: l.status not in ('passed', 'failed'))
            if incomplete_lines:
                raise UserError(_(
                    'Every checklist item must be marked Passed or Failed before submitting %s. Pending: %s',
                    rec.name,
                    ', '.join(incomplete_lines.mapped('name')),
                ))
            lines_with_photo = rec.line_ids.filtered('photo')
            if len(lines_with_photo) < len(rec.line_ids):
                missing_photos = rec.line_ids - lines_with_photo
                raise UserError(_(
                    'Every checklist item requires a photo attachment before submitting %s. Missing photo on: %s',
                    rec.name,
                    ', '.join(missing_photos.mapped('name')),
                ))
            rec.with_context(skip_state_lock=True).write({
                'state': 'submitted',
                'quality_user_id': self.env.user.id,
            })
            rec.message_post(body=_('PDI submitted by Quality Team (%s) for Quality Inspector review.', self.env.user.name))
        return True

    def _send_customer_pdi_result_email(self):
        template = self.env.ref('automobile_sales.mail_template_pdi_result_customer', raise_if_not_found=False)
        for rec in self:
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=rec.inspector_id or rec.quality_user_id or self.env.user,
                    force_send=False,
                )
                rec.with_context(skip_state_lock=True).write({'pdi_result_email_sent': True})
                rec.message_post(body=_(
                    'PDI inspection result email sent to %s (%s).',
                    rec.partner_id.display_name,
                    rec.partner_id.email,
                ))

    def _ensure_rto_record(self):
        Rto = self.env['automobile.rto.registration'].sudo()
        for rec in self:
            order = rec.sale_order_id
            if not order or order.rto_id:
                continue
            vehicle = order._assign_or_create_fleet_unit()
            rto = Rto.create({
                'sale_order_id': order.id,
                'company_id': order.company_id.id,
                'fleet_vehicle_id': vehicle.id if vehicle else False,
            })
            order.sudo().write({'rto_id': rto.id})
            order.message_post(body=_(
                'PDI Checklist (%s) passed.  RTO Registration (%s) created.',
                rec.name,
                rto.name,
            ))
            if rec.picking_id:
                rec.picking_id.message_post(body=_(
                    'PDI Checklist (%s) passed. RTO Registration (%s) created.',
                    rec.name,
                    rto.name,
                ))

    def _finalize_pass_pdi(self, override_reason=False):
        now = fields.Datetime.now()
        for rec in self:
            pending_lines = rec.line_ids.filtered(lambda l: l.status == 'pending')
            if pending_lines:
                pending_lines.with_context(skip_state_lock=True).write({
                    'status': 'passed',
                })
            vals = {
                'state': 'passed',
                'inspector_id': self.env.user.id,
                'inspection_date': now,
            }
            if override_reason:
                vals.update({
                    'override_reason': override_reason,
                    'overridden_by_id': self.env.user.id,
                    'override_date': now,
                })
            rec.with_context(skip_state_lock=True).write(vals)
            if override_reason:
                rec.message_post(body=_(
                    'PDI marked PASSED (with override by Quality Inspector %s). Override Reason: %s',
                    self.env.user.name,
                    override_reason,
                ))
            else:
                rec.message_post(body=_('PDI marked PASSED by Quality Inspector %s.', self.env.user.name))
            rec._ensure_rto_record()
            rec._send_customer_pdi_result_email()
            rec.sale_order_id.sudo()._check_and_send_delivery_ready_email()

    def action_pass_pdi(self):
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can mark PDI as Passed.'))
        if any(r.state not in ('in_progress', 'submitted') for r in self):
            raise UserError(_('Only In Progress or Submitted PDI inspections can be marked Passed.'))
        failed_pdis = self.filtered(lambda r: r.line_ids.filtered(lambda l: l.status == 'failed'))
        if failed_pdis:
            if len(self) > 1:
                raise UserError(_(
                    'PDI %s has failed checklist item(s). Please open it individually to provide an override reason.',
                    ', '.join(failed_pdis.mapped('name')),
                ))
            return {
                'name': _('Override Failed PDI Checks'),
                'type': 'ir.actions.act_window',
                'res_model': 'automobile.pdi.override.wizard',
                'view_mode': 'form',
                'views': [(False, 'form')],
                'target': 'new',
                'context': {'default_pdi_id': self.id},
            }
        self._finalize_pass_pdi()
        return True

    def action_fail_pdi(self):
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can mark PDI as Failed.'))
        self.ensure_one()
        if self.state not in ('in_progress', 'submitted'):
            raise UserError(_('Only In Progress or Submitted PDI inspections can be marked Failed.'))
        return {
            'name': _('Failed PDI Disposition'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.pdi.fail.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_pdi_id': self.id},
        }

    def _create_followup_pdi(self, reason='repair_completed', source_label=''):
        self.ensure_one()
        order = self.sale_order_id
        vehicle = order._assign_or_create_fleet_unit()
        new_pdi = self.env['automobile.pdi'].sudo().create({
            'sale_order_id': order.id,
            'picking_id': self.picking_id.id if self.picking_id else False,
            'company_id': order.company_id.id,
            'fleet_vehicle_id': vehicle.id if vehicle else False,
            'previous_pdi_id': self.id,
            'attempt_number': (self.attempt_number or 1) + 1,
            'quality_user_id': self.quality_user_id.id if self.quality_user_id else self.env.user.id,
        })
        order.sudo().write({'pdi_id': new_pdi.id})
        msg = _(
            'New PDI Inspection (%s — Attempt #%s) created (%s) following failed %s.',
            new_pdi.name,
            new_pdi.attempt_number,
            source_label or reason,
            self.name,
        )
        new_pdi.message_post(body=msg)
        order.message_post(body=msg)
        if self.picking_id:
            self.picking_id.message_post(body=msg)
        return new_pdi

    def _find_vendor_source_for_product(self):
        self.ensure_one()
        if self.vehicle_product_id:
            in_move = self.env['stock.move'].sudo().search([
                ('product_id', '=', self.vehicle_product_id.id),
                ('state', '=', 'done'),
                ('picking_id.picking_type_code', '=', 'incoming'),
                ('picking_id.location_id.usage', '=', 'supplier'),
            ], order='date desc, id desc', limit=1)
            if in_move and in_move.picking_id:
                picking = in_move.picking_id
                vendor = picking.partner_id or (picking.purchase_id.partner_id if picking.purchase_id else False)
                return picking, vendor
        return self.env['stock.picking'], self.env['res.partner']

    def _initiate_vendor_return_picking(self, source_picking, vendor, reason):
        self.ensure_one()
        so_picking = self.picking_id or self.sale_order_id.picking_ids.filtered(
            lambda pk: pk.picking_type_code == 'outgoing' and pk.state not in ('done', 'cancel')
        )[:1]
        product = self.vehicle_product_id or (so_picking.move_ids[:1].product_id if so_picking else False)
        if so_picking and so_picking.state in ('confirmed', 'waiting', 'partially_available', 'assigned'):
            so_picking.sudo().do_unreserve()
        if self.sale_order_id.fleet_vehicle_id:
            self.sale_order_id.sudo().write({'fleet_vehicle_id': False})

        return_picking = False
        if source_picking and source_picking.exists():
            return_picking = source_picking.sudo()._create_return()
            veh_moves = return_picking.move_ids.filtered(lambda m: m.product_id == product)
            other_moves = return_picking.move_ids - veh_moves
            if other_moves:
                other_moves.unlink()
            ret_move = veh_moves[:1]
            if ret_move:
                ret_move.write({'product_uom_qty': 1.0})
                return_picking.write({
                    'partner_id': vendor.id if vendor else return_picking.partner_id.id,
                    'origin': f'{source_picking.name} / {self.name}',
                    'note': reason,
                })
                return_picking.action_confirm()
                return_picking.action_assign()
        else:
            warehouse = (
                so_picking.picking_type_id.warehouse_id
                if so_picking and so_picking.picking_type_id.warehouse_id
                else self.env['stock.warehouse'].sudo().search([('company_id', '=', self.company_id.id)], limit=1)
            )
            supplier_loc = self.env['stock.location'].sudo().search([('usage', '=', 'supplier')], limit=1)
            out_type = warehouse.out_type_id if warehouse else self.env['stock.picking.type'].sudo().search([
                ('company_id', '=', self.company_id.id),
                ('code', '=', 'outgoing'),
            ], limit=1)
            if warehouse and supplier_loc and out_type and product:
                return_picking = self.env['stock.picking'].sudo().create({
                    'picking_type_id': out_type.id,
                    'location_id': warehouse.lot_stock_id.id,
                    'location_dest_id': supplier_loc.id,
                    'partner_id': vendor.id if vendor else False,
                    'origin': f'{self.name} (Vendor Return)',
                    'note': reason,
                    'company_id': self.company_id.id,
                })
                self.env['stock.move'].sudo().create({
                    'product_id': product.id,
                    'product_uom_qty': 1.0,
                    'uom_id': product.uom_id.id,
                    'picking_id': return_picking.id,
                    'location_id': warehouse.lot_stock_id.id,
                    'location_dest_id': supplier_loc.id,
                    'company_id': self.company_id.id,
                })
                return_picking.action_confirm()
                return_picking.action_assign()
        return return_picking, so_picking

    def _has_other_stock_for_replacement(self, so_picking):
        self.ensure_one()
        product = self.vehicle_product_id
        if not product:
            return False
        warehouse = (
            so_picking.picking_type_id.warehouse_id
            if so_picking and so_picking.picking_type_id.warehouse_id
            else self.env['stock.warehouse'].sudo().search([('company_id', '=', self.company_id.id)], limit=1)
        )
        stock_loc = warehouse.lot_stock_id if warehouse else False
        if not stock_loc:
            return False
        free_qty = self.env['stock.quant'].sudo()._get_available_quantity(product, stock_loc)
        return free_qty >= 1.0

    def _apply_failure_disposition(self, disposition, reason, repair_user=False, repair_notes='', source_picking=False, vendor=False):
        self.ensure_one()
        if self.state not in ('in_progress', 'submitted'):
            raise UserError(_('Only In Progress or Submitted PDI inspections can be marked Failed.'))
        now = fields.Datetime.now()
        vals = {
            'state': 'failed',
            'inspector_id': self.env.user.id,
            'inspection_date': now,
            'failure_disposition': disposition,
            'failure_reason': reason,
        }
        if disposition == 'repair':
            repair = self.env['repair.order'].sudo().with_company(self.company_id).create({
                'product_id': self.vehicle_product_id.id,
                'picking_id': self.picking_id.id if self.picking_id else False,
                'partner_id': self.partner_id.id if self.partner_id else False,
                'user_id': repair_user.id if repair_user else self.env.user.id,
                'internal_notes': f'{reason}\n{repair_notes}'.strip(),
                'automobile_pdi_id': self.id,
                'automobile_sale_order_id': self.sale_order_id.id,
            })
            repair.action_validate()
            vals['repair_order_id'] = repair.id
            self.with_context(skip_state_lock=True).write(vals)
            self.message_post(body=_(
                'PDI marked FAILED by %s. Disposition: Repair Vehicle (%s assigned to %s). Reason: %s',
                self.env.user.name,
                repair.name,
                (repair_user or self.env.user).name,
                reason,
            ))
        elif disposition == 'vendor_return':
            if not source_picking or not vendor:
                auto_picking, auto_vendor = self._find_vendor_source_for_product()
                source_picking = source_picking or auto_picking
                vendor = vendor or auto_vendor
            return_picking, so_picking = self._initiate_vendor_return_picking(source_picking, vendor, reason)
            if return_picking:
                vals['return_picking_id'] = return_picking.id

            has_stock = self._has_other_stock_for_replacement(so_picking)
            if has_stock and so_picking:
                self.with_context(skip_state_lock=True).write(vals)
                so_picking.sudo().action_assign()
                new_pdi = self._create_followup_pdi(
                    reason='stock_replacement_reserved',
                    source_label=_('In-Stock Replacement Reserved'),
                )
                self.message_post(body=_(
                    'PDI marked FAILED by %s. Disposition: Return to Vendor (%s). Replacement already in stock: reserved available vehicle and created fresh PDI %s.',
                    self.env.user.name,
                    return_picking.name if return_picking else '-',
                    new_pdi.name,
                ))
            else:
                if not vendor:
                    raise UserError(_('Please select the Purchase Vendor so a Replacement Purchase Order can be created.'))
                po = self.env['purchase.order'].sudo().with_company(self.company_id).create({
                    'partner_id': vendor.id,
                    'origin': f'{self.name} / {self.sale_order_id.name}',
                    'automobile_source_pdi_id': self.id,
                    'automobile_sale_order_id': self.sale_order_id.id,
                    'order_line': [
                        Command.create({
                            'product_id': self.vehicle_product_id.id,
                            'product_qty': 1.0,
                            'name': _('%s (PDI Replacement for %s)', self.vehicle_product_id.display_name, self.name),
                        })
                    ],
                })
                vals['replacement_po_id'] = po.id
                self.with_context(skip_state_lock=True).write(vals)
                self.message_post(body=_(
                    'PDI marked FAILED by %s. Disposition: Return to Vendor (%s). Replacement Purchase Order %s created because no good stock is available.',
                    self.env.user.name,
                    return_picking.name if return_picking else '-',
                    po.name,
                ))
        return True

    def action_view_sale_order(self):
        self.ensure_one()
        return {
            'name': _('Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }

    def action_view_picking(self):
        self.ensure_one()
        return {
            'name': _('Delivery Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'res_id': self.picking_id.id,
            'view_mode': 'form',
        }

    def action_view_fleet_vehicle(self):
        self.ensure_one()
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }

    def action_view_repair_order(self):
        self.ensure_one()
        return {
            'name': _('Repair Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'repair.order',
            'res_id': self.repair_order_id.id,
            'view_mode': 'form',
        }

    def action_view_return_picking(self):
        self.ensure_one()
        return {
            'name': _('Vendor Return Transfer'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'res_id': self.return_picking_id.id,
            'view_mode': 'form',
        }

    def action_view_replacement_po(self):
        self.ensure_one()
        return {
            'name': _('Replacement Purchase Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'res_id': self.replacement_po_id.id,
            'view_mode': 'form',
        }


class AutomobilePdiLine(models.Model):
    _name = 'automobile.pdi.line'
    _description = 'Vehicle PDI Checklist Line'
    _order = 'sequence, id'

    pdi_id = fields.Many2one(
        'automobile.pdi',
        string='PDI Record',
        required=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(related='pdi_id.company_id', store=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Check Item', required=True)
    status = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('passed', 'Passed'),
            ('failed', 'Failed'),
        ],
        default='pending',
        required=True,
    )
    verified_by_id = fields.Many2one('res.users', string='Verified By', readonly=True)
    checked_date = fields.Datetime(string='Checked Date & Time', readonly=True)
    photo = fields.Binary(string='Photo', attachment=True)
    photo_filename = fields.Char(string='Photo File Name')
    remarks = fields.Char(string='Remarks')

    def _check_parent_lock(self, records=None):
        if self.env.context.get('skip_state_lock'):
            return
        recs = records if records is not None else self
        if any(l.pdi_id.state in ('passed', 'failed') for l in recs):
            raise AccessError(_('Completed or Failed PDI checklist items are preserved for audit and cannot be edited.'))
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            if any(l.pdi_id.state == 'submitted' for l in recs):
                raise AccessError(_('PDI checklist items cannot be edited after submission. Only a Quality Inspector can modify them.'))

    def write(self, vals):
        self._check_parent_lock()
        vals = dict(vals)
        if 'status' in vals:
            if vals['status'] in ('passed', 'failed'):
                vals['verified_by_id'] = self.env.user.id
                vals['checked_date'] = fields.Datetime.now()
            else:
                vals['verified_by_id'] = False
                vals['checked_date'] = False
        res = super().write(vals)
        for line in self:
            if 'status' in vals or 'remarks' in vals:
                line.pdi_id.message_post(body=_(
                    'Checklist item "%s" updated: Status=%s, Checked By=%s, Date/Time=%s, Remarks=%s.',
                    line.name,
                    line.status,
                    line.verified_by_id.name or '-',
                    line.checked_date or '-',
                    line.remarks or '-',
                ))
        return res

    @api.model_create_multi
    def create(self, vals_list):
        now = fields.Datetime.now()
        prepared = []
        for vals in vals_list:
            item = dict(vals)
            if item.get('status') in ('passed', 'failed'):
                item.setdefault('verified_by_id', self.env.user.id)
                item.setdefault('checked_date', now)
            prepared.append(item)
        lines = super().create(prepared)
        if not self.env.context.get('skip_state_lock') and not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            if any(l.pdi_id.state in ('submitted', 'passed', 'failed') for l in lines):
                raise AccessError(_('Cannot add checklist lines after PDI submission.'))
        return lines

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(l.pdi_id.state != 'draft' for l in self):
            raise UserError(_('Checklist lines cannot be deleted when PDI is not in Draft state.'))
