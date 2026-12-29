    # -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import AccessError


class AutomobileVehicleHierarchy(models.AbstractModel):
    """Read-only hierarchy data provider for the Vehicle Lifecycle Hierarchy UI."""

    _name = 'automobile.vehicle.hierarchy'
    _description = 'Vehicle Lifecycle Hierarchy'

    # ------------------------------------------------------------------
    # Security & Scope Helpers
    # ------------------------------------------------------------------

    @api.model
    def _check_hierarchy_access(self):
        user = self.env.user
        allowed = (
            user.has_group('automobile_sales.group_automobile_inventory_manager')
            or user.has_group('automobile_sales.group_automobile_admin')
            or user.has_group('base.group_system')
        )
        if not allowed:
            raise AccessError(_(
                'Access denied. Only Fleet & Plant Officers and Dealership Administrators '
                'can access the Vehicle Lifecycle Hierarchy.'
            ))

    @api.model
    def _company_domain(self, model_name):
        model = self.env[model_name]
        if 'company_id' in model._fields:
            return ['|', ('company_id', '=', False), ('company_id', 'in', self.env.companies.ids)]
        return []

    @api.model
    def _initials(self, name):
        if not name:
            return '?'
        parts = [p for p in name.strip().split() if p]
        if len(parts) >= 2:
            return (parts[0][0] + parts[-1][0]).upper()
        return parts[0][:2].upper()

    @api.model
    def _emp(self, record, role):
        if not record:
            return None
        if record._name == 'hr.employee':
            return {
                'name': record.name,
                'initials': self._initials(record.name),
                'role': role,
                'employee_id': record.id,
                'user_id': record.user_id.id if record.user_id else False,
            }
        if record._name == 'res.users':
            emp = record.employee_id if 'employee_id' in record._fields else False
            return {
                'name': record.name,
                'initials': self._initials(record.name),
                'role': role,
                'user_id': record.id,
                'employee_id': emp.id if emp else False,
            }
        return None

    @api.model
    def _collect_employees(self, items):
        seen = set()
        result = []
        for item in items:
            if not item:
                continue
            key = (item.get('user_id') or 0, item.get('employee_id') or 0, item.get('role') or '')
            if key in seen:
                continue
            seen.add(key)
            result.append(item)
        return result

    @api.model
    def _tone_from_state(self, state):
        if not state:
            return 'secondary'
        s = str(state).lower()
        if s in (
            'done', 'paid', 'posted', 'completed', 'registered', 'issued',
            'passed', 'approved', 'allotted', 'affixed', 'digital_issued',
            'delivered', 'sale', 'evaluated', 'traded_in', 'credit_released',
        ):
            return 'success'
        if s in (
            'in_progress', 'in_repair', 'inspection', 'qc_pending', 'submitted',
            'payment_initiated', 'registration', 'confirmed', 'assigned',
            'ready', 'sent', 'requested', 'auction_pending', 'in_payment',
        ):
            return 'info'
        if s in (
            'draft', 'pending', 'waiting', 'payment_requested', 'partial',
            'rework', 'pending_approval', 'scheduled', 'not_paid',
        ):
            return 'warning'
        if s in ('cancel', 'cancelled', 'failed', 'rejected', 'expired'):
            return 'danger'
        return 'secondary'

    @api.model
    def _fmt_date(self, val):
        if not val:
            return ''
        if hasattr(val, 'strftime'):
            return val.strftime('%d %b %Y')
        return str(val)

    @api.model
    def _fmt_money(self, amount, currency=None):
        if amount is None or amount is False:
            return ''
        curr = currency or self.env.company.currency_id
        symbol = curr.symbol or ''
        return f'{symbol}{amount:,.2f}' if curr.position == 'before' else f'{amount:,.2f} {symbol}'.strip()

    @api.model
    def _sel_label(self, record, field_name):
        val = record[field_name]
        if not val:
            return ''
        field = record._fields.get(field_name)
        if field and field.type == 'selection':
            sel = dict(field._description_selection(self.env))
            return sel.get(val, str(val))
        return str(val)

    @api.model
    def _make_node(
        self,
        node_id,
        category,
        model_label,
        title,
        subtitle='',
        reference='',
        status='',
        status_tone='secondary',
        date='',
        amount='',
        res_model=False,
        res_id=False,
        employees=None,
        metadata=None,
        children=None,
        parent_id=False,
        download_url=False,
    ):
        return {
            'id': node_id,
            'parent_id': parent_id,
            'category': category,
            'model_label': model_label,
            'title': title or '',
            'subtitle': subtitle or '',
            'reference': reference or '',
            'status': status or '',
            'status_tone': status_tone or 'secondary',
            'date': date or '',
            'amount': amount or '',
            'res_model': res_model or False,
            'res_id': res_id or False,
            'download_url': download_url or False,
            'employees': employees or [],
            'metadata': [m for m in (metadata or []) if m.get('value') not in (False, None, '')],
            'children': children or [],
        }

    # ------------------------------------------------------------------
    # Customer & Vehicle Filtering Endpoints
    # ------------------------------------------------------------------

    @api.model
    def _get_customer_vehicle_ids(self, partner):
        """Return all fleet.vehicle IDs related to a customer across sales, service, RTO, insurance, trade-in."""
        if not partner:
            return []
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        comp_dom = self._company_domain('fleet.vehicle')
        vehicle_ids = set()

        # Direct driver / future driver on fleet.vehicle
        direct = FleetVehicle.search(comp_dom + ['|', ('driver_id', '=', partner.id), ('future_driver_id', '=', partner.id)])
        vehicle_ids.update(direct.ids)

        # Sales Orders
        so_dom = self._company_domain('sale.order') + [
            ('partner_id', '=', partner.id),
            ('fleet_vehicle_id', '!=', False),
        ]
        for so in self.env['sale.order'].sudo().search(so_dom):
            vehicle_ids.add(so.fleet_vehicle_id.id)

        # Service Job Cards
        sjc_dom = self._company_domain('automobile.service.job.card') + [
            ('partner_id', '=', partner.id),
            ('fleet_vehicle_id', '!=', False),
        ]
        for sjc in self.env['automobile.service.job.card'].sudo().search(sjc_dom):
            vehicle_ids.add(sjc.fleet_vehicle_id.id)

        # RTO Registrations
        rto_dom = self._company_domain('automobile.rto.registration') + [
            ('partner_id', '=', partner.id),
            ('fleet_vehicle_id', '!=', False),
        ]
        for rto in self.env['automobile.rto.registration'].sudo().search(rto_dom):
            vehicle_ids.add(rto.fleet_vehicle_id.id)

        # Insurance Policies
        ins_dom = self._company_domain('automobile.insurance.policy') + [
            ('partner_id', '=', partner.id),
            ('fleet_vehicle_id', '!=', False),
        ]
        for pol in self.env['automobile.insurance.policy'].sudo().search(ins_dom):
            vehicle_ids.add(pol.fleet_vehicle_id.id)

        # Trade-Ins
        ti_dom = self._company_domain('automobile.trade.in') + [
            ('partner_id', '=', partner.id),
            ('fleet_vehicle_id', '!=', False),
        ]
        for ti in self.env['automobile.trade.in'].sudo().search(ti_dom):
            vehicle_ids.add(ti.fleet_vehicle_id.id)

        return list(vehicle_ids)

    @api.model
    def _resolve_vehicle_customer(self, vehicle):
        """Find the primary customer (res.partner) associated with a fleet.vehicle."""
        if vehicle.driver_id:
            return vehicle.driver_id
        so = self.env['sale.order'].sudo().search(
            self._company_domain('sale.order') + [
                ('fleet_vehicle_id', '=', vehicle.id),
                ('state', '!=', 'cancel'),
            ],
            order='id desc',
            limit=1,
        )
        if so and so.partner_id:
            return so.partner_id
        sjc = self.env['automobile.service.job.card'].sudo().search(
            self._company_domain('automobile.service.job.card') + [
                ('fleet_vehicle_id', '=', vehicle.id),
            ],
            order='id desc',
            limit=1,
        )
        if sjc and sjc.partner_id:
            return sjc.partner_id
        ti = self.env['automobile.trade.in'].sudo().search(
            self._company_domain('automobile.trade.in') + [
                ('fleet_vehicle_id', '=', vehicle.id),
            ],
            order='id desc',
            limit=1,
        )
        if ti and ti.partner_id:
            return ti.partner_id
        return self.env['res.partner']

    @api.model
    def _serialize_vehicle_option(self, vehicle):
        role_label = self._sel_label(vehicle, 'vehicle_role') if 'vehicle_role' in vehicle._fields else ''
        return {
            'id': vehicle.id,
            'name': vehicle.name or vehicle.model_id.name or f'Vehicle #{vehicle.id}',
            'vin_sn': vehicle.vin_sn or '',
            'license_plate': vehicle.license_plate or '',
            'model_name': vehicle.model_id.name if vehicle.model_id else '',
            'role': role_label,
            'state': vehicle.state_id.name if vehicle.state_id else '',
        }

    @api.model
    def search_customers(self, query='', limit=20):
        self._check_hierarchy_access()
        Partner = self.env['res.partner'].sudo()
        dom = [('active', '=', True)]
        q = (query or '').strip()
        if q:
            dom += ['|', '|', '|',
                    ('name', 'ilike', q),
                    ('email', 'ilike', q),
                    ('phone', 'ilike', q),
                    ('vat', 'ilike', q)]
        else:
            # Prefer customers with vehicles/orders when query is empty
            dom += [('customer_rank', '>', 0)]
        partners = Partner.search(dom, order='name asc', limit=limit)
        if not partners and not q:
            partners = Partner.search([('active', '=', True)], order='id desc', limit=limit)
        return [
            {
                'id': p.id,
                'name': p.name,
                'phone': p.phone or '',
                'email': p.email or '',
                'city': p.city or '',
                'vehicle_count': len(self._get_customer_vehicle_ids(p)),
            }
            for p in partners
        ]

    @api.model
    def search_vehicles(self, query='', partner_id=False, limit=25):
        self._check_hierarchy_access()
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        dom = self._company_domain('fleet.vehicle')
        if partner_id:
            partner = self.env['res.partner'].sudo().browse(int(partner_id))
            if not partner.exists():
                return []
            v_ids = self._get_customer_vehicle_ids(partner)
            if not v_ids:
                return []
            dom.append(('id', 'in', v_ids))
        q = (query or '').strip()
        if q:
            dom += ['|', '|', '|', '|', '|',
                    ('name', 'ilike', q),
                    ('vin_sn', 'ilike', q),
                    ('engine_number', 'ilike', q),
                    ('license_plate', 'ilike', q),
                    ('lot_id.name', 'ilike', q),
                    ('model_id.name', 'ilike', q)]
        vehicles = FleetVehicle.search(dom, order='id desc', limit=limit)
        return [self._serialize_vehicle_option(v) for v in vehicles]

    # ------------------------------------------------------------------
    # Shared Invoice & Payment Sub-Node Builder
    # ------------------------------------------------------------------

    @api.model
    def _get_reconciled_payments(self, move):
        """Return all account.payment records reconciled with an account.move."""
        payments = self.env['account.payment'].sudo()
        if hasattr(move, '_get_reconciled_payments'):
            payments |= move._get_reconciled_payments()
        else:
            for line in move.line_ids:
                for partial in (line.matched_debit_ids | line.matched_credit_ids):
                    if partial.debit_move_id.payment_id:
                        payments |= partial.debit_move_id.payment_id
                    if partial.credit_move_id.payment_id:
                        payments |= partial.credit_move_id.payment_id
        return payments.sorted(key=lambda p: p.id)

    @api.model
    def _build_payment_node(self, payment, parent_node_id, category, role_label='Payment'):
        p_type = 'Inbound' if payment.payment_type == 'inbound' else 'Outbound'
        emp = self._emp(payment.create_uid, role_label)
        return self._make_node(
            node_id=f'{parent_node_id}_pay_{payment.id}',
            parent_id=parent_node_id,
            category=category,
            model_label='account.payment',
            title=payment.name or f'Payment #{payment.id}',
            subtitle=f'{p_type} · {payment.journal_id.name if payment.journal_id else ""}'.strip(' ·'),
            reference=payment.memo or payment.name or '',
            status=self._sel_label(payment, 'state'),
            status_tone=self._tone_from_state(payment.state),
            date=self._fmt_date(payment.date),
            amount=self._fmt_money(payment.amount, payment.currency_id),
            res_model='account.payment',
            res_id=payment.id,
            employees=self._collect_employees([emp]),
            metadata=[
                {'label': 'Payment Ref', 'value': payment.name},
                {'label': 'Type', 'value': p_type},
                {'label': 'Journal', 'value': payment.journal_id.name if payment.journal_id else ''},
                {'label': 'Partner', 'value': payment.partner_id.name if payment.partner_id else ''},
                {'label': 'Amount', 'value': self._fmt_money(payment.amount, payment.currency_id)},
                {'label': 'Date', 'value': self._fmt_date(payment.date)},
                {'label': 'Memo / Ref', 'value': payment.memo or ''},
                {'label': 'Status', 'value': self._sel_label(payment, 'state')},
            ],
        )

    @api.model
    def _build_invoice_and_payment_nodes(self, moves, parent_node_id, category, role_label='Billing'):
        nodes = []
        for move in moves.sorted(key=lambda m: m.id):
            move_node_id = f'{parent_node_id}_inv_{move.id}'
            payments = self._get_reconciled_payments(move)
            payment_children = [
                self._build_payment_node(p, move_node_id, category, role_label=role_label)
                for p in payments
            ]
            move_type_label = self._sel_label(move, 'move_type') or 'Invoice'
            pay_state = self._sel_label(move, 'payment_state') or self._sel_label(move, 'state')
            tone = self._tone_from_state(move.payment_state if move.state == 'posted' else move.state)
            emp = self._emp(move.invoice_user_id or move.create_uid, role_label)
            nodes.append(self._make_node(
                node_id=move_node_id,
                parent_id=parent_node_id,
                category=category,
                model_label='account.move',
                title=move.name or f'Move #{move.id}',
                subtitle=f'{move_type_label} · {move.partner_id.name if move.partner_id else ""}'.strip(' ·'),
                reference=move.ref or move.payment_reference or '',
                status=pay_state,
                status_tone=tone,
                date=self._fmt_date(move.invoice_date or move.date),
                amount=self._fmt_money(move.amount_total, move.currency_id),
                res_model='account.move',
                res_id=move.id,
                employees=self._collect_employees([emp]),
                metadata=[
                    {'label': 'Document', 'value': move.name},
                    {'label': 'Type', 'value': move_type_label},
                    {'label': 'Partner', 'value': move.partner_id.name if move.partner_id else ''},
                    {'label': 'Total', 'value': self._fmt_money(move.amount_total, move.currency_id)},
                    {'label': 'Residual Due', 'value': self._fmt_money(move.amount_residual, move.currency_id)},
                    {'label': 'Payment Status', 'value': pay_state},
                    {'label': 'Invoice Date', 'value': self._fmt_date(move.invoice_date or move.date)},
                ],
                children=payment_children,
            ))
        return nodes

    # ------------------------------------------------------------------
    # Branch Builders (A - E)
    # ------------------------------------------------------------------

    @api.model
    def _build_branch_a_purchase(self, vehicle):
        nodes = []
        po_records = self.env['purchase.order'].sudo()

        # 1. From vehicle lot -> stock.move.line -> purchase_line_id
        if vehicle.lot_id:
            smls = self.env['stock.move.line'].sudo().search([
                ('lot_id', '=', vehicle.lot_id.id),
                ('state', '=', 'done'),
            ])
            for sml in smls:
                if sml.move_id and sml.move_id.purchase_line_id:
                    po_records |= sml.move_id.purchase_line_id.order_id

        # 2. Replacement / PDI / SO / HSRP linked POs
        so_records = self.env['sale.order'].sudo().search(
            self._company_domain('sale.order') + [('fleet_vehicle_id', '=', vehicle.id)]
        )
        pdis = so_records.mapped('pdi_ids')
        rto_records = self.env['automobile.rto.registration'].sudo().search(
            self._company_domain('automobile.rto.registration') + [
                '|', ('fleet_vehicle_id', '=', vehicle.id), ('sale_order_id', 'in', so_records.ids),
            ]
        )
        plates = rto_records.mapped('license_plate_id')

        po_domain_parts = []
        if pdis:
            po_domain_parts.append(('automobile_source_pdi_id', 'in', pdis.ids))
        if so_records:
            po_domain_parts.append(('automobile_sale_order_id', 'in', so_records.ids))
        if plates:
            po_domain_parts.append(('automobile_license_plate_id', 'in', plates.ids))
        if po_domain_parts:
            or_dom = ['|'] * (len(po_domain_parts) - 1) + po_domain_parts
            po_records |= self.env['purchase.order'].sudo().search(
                self._company_domain('purchase.order') + or_dom
            )

        for po in po_records.sorted(key=lambda p: p.id):
            po_node_id = f'v{vehicle.id}_po_{po.id}'
            inv_children = self._build_invoice_and_payment_nodes(
                po.invoice_ids.filtered(lambda m: m.state != 'cancel'),
                po_node_id,
                'purchase',
                role_label='Accounts / Buyer',
            )
            emp = self._emp(po.user_id, 'Buyer')
            nodes.append(self._make_node(
                node_id=po_node_id,
                category='purchase',
                model_label='purchase.order',
                title=po.name,
                subtitle=po.partner_id.name if po.partner_id else 'Vendor',
                reference=po.partner_ref or '',
                status=self._sel_label(po, 'state'),
                status_tone=self._tone_from_state(po.state),
                date=self._fmt_date(po.date_order),
                amount=self._fmt_money(po.amount_total, po.currency_id),
                res_model='purchase.order',
                res_id=po.id,
                employees=self._collect_employees([emp]),
                metadata=[
                    {'label': 'PO Reference', 'value': po.name},
                    {'label': 'Vendor', 'value': po.partner_id.name if po.partner_id else ''},
                    {'label': 'Order Date', 'value': self._fmt_date(po.date_order)},
                    {'label': 'Total', 'value': self._fmt_money(po.amount_total, po.currency_id)},
                    {'label': 'Status', 'value': self._sel_label(po, 'state')},
                ],
                children=inv_children,
            ))

        # 3. Trade-In reverse acquisition if vehicle was acquired via trade-in
        trade_ins = self.env['automobile.trade.in'].sudo().search(
            self._company_domain('automobile.trade.in') + [('fleet_vehicle_id', '=', vehicle.id)]
        )
        for ti in trade_ins:
            emps = self._collect_employees([
                self._emp(ti.trade_employee_id, 'Trade-In Evaluator'),
                self._emp(ti.inspector_id, 'Inspector'),
            ])
            nodes.append(self._make_node(
                node_id=f'v{vehicle.id}_acq_ti_{ti.id}',
                category='purchase',
                model_label='automobile.trade.in',
                title=ti.name or f'Trade-In #{ti.id}',
                subtitle=f'Acquired from {ti.partner_id.name}' if ti.partner_id else 'Trade-In Acquisition',
                status=self._sel_label(ti, 'state'),
                status_tone=self._tone_from_state(ti.state),
                date=self._fmt_date(ti.create_date),
                amount=self._fmt_money(ti.assessed_value or ti.expected_price, ti.currency_id),
                res_model='automobile.trade.in',
                res_id=ti.id,
                employees=emps,
                metadata=[
                    {'label': 'Trade-In Ref', 'value': ti.name},
                    {'label': 'Customer', 'value': ti.partner_id.name if ti.partner_id else ''},
                    {'label': 'Approved Valuation', 'value': self._fmt_money(ti.assessed_value, ti.currency_id)},
                    {'label': 'Linked Sale Order', 'value': ti.sale_order_id.name if ti.sale_order_id else ''},
                    {'label': 'Status', 'value': self._sel_label(ti, 'state')},
                ],
            ))

        return {
            'key': 'A',
            'code': 'A',
            'title': 'Purchase History',
            'category': 'purchase',
            'nodes': nodes,
        }

    @api.model
    def _build_branch_b_stock(self, vehicle):
        nodes = []
        if vehicle.lot_id:
            smls = self.env['stock.move.line'].sudo().search(
                [('lot_id', '=', vehicle.lot_id.id)],
                order='date asc, id asc',
            )
            for sml in smls:
                picking = sml.picking_id
                src = sml.location_id.complete_name if sml.location_id else ''
                dst = sml.location_dest_id.complete_name if sml.location_dest_id else ''
                emp = self._emp(picking.user_id if picking else sml.create_uid, 'Warehouse / Dispatcher')
                nodes.append(self._make_node(
                    node_id=f'v{vehicle.id}_sml_{sml.id}',
                    category='stock',
                    model_label='stock.picking' if picking else 'stock.move.line',
                    title=picking.name if picking else (sml.reference or f'Move #{sml.id}'),
                    subtitle=f'{src} → {dst}',
                    status=self._sel_label(sml, 'state'),
                    status_tone=self._tone_from_state(sml.state),
                    date=self._fmt_date(sml.date),
                    res_model='stock.picking' if picking else 'stock.move.line',
                    res_id=picking.id if picking else sml.id,
                    employees=self._collect_employees([emp]),
                    metadata=[
                        {'label': 'Transfer', 'value': picking.name if picking else sml.reference},
                        {'label': 'From', 'value': src},
                        {'label': 'To', 'value': dst},
                        {'label': 'Lot / VIN', 'value': vehicle.lot_id.name},
                        {'label': 'Qty', 'value': str(sml.quantity)},
                        {'label': 'Date', 'value': self._fmt_date(sml.date)},
                        {'label': 'State', 'value': self._sel_label(sml, 'state')},
                    ],
                ))

            quants = self.env['stock.quant'].sudo().search([
                ('lot_id', '=', vehicle.lot_id.id),
                ('quantity', '>', 0),
                ('location_id.usage', '=', 'internal'),
            ])
            for q in quants:
                nodes.append(self._make_node(
                    node_id=f'v{vehicle.id}_quant_{q.id}',
                    category='stock',
                    model_label='stock.quant',
                    title=q.location_id.complete_name,
                    subtitle=f'On Hand: {q.quantity:g} unit(s)',
                    status='In Stock',
                    status_tone='success',
                    res_model='stock.quant',
                    res_id=q.id,
                    metadata=[
                        {'label': 'Location', 'value': q.location_id.complete_name},
                        {'label': 'Lot / VIN', 'value': vehicle.lot_id.name},
                        {'label': 'On Hand Qty', 'value': str(q.quantity)},
                        {'label': 'Reserved Qty', 'value': str(q.reserved_quantity)},
                    ],
                ))

        return {
            'key': 'B',
            'code': 'B',
            'title': 'Stock Movements',
            'category': 'stock',
            'nodes': nodes,
        }

    @api.model
    def _build_branch_c_crm(self, vehicle, so_records, customer=None):
        nodes = []
        leads = so_records.mapped('opportunity_id')
        job_cards = so_records.mapped('job_card_id')
        if not job_cards and so_records:
            job_cards = self.env['automobile.job.card'].sudo().search(
                self._company_domain('automobile.job.card') + [('sale_order_ids', 'in', so_records.ids)]
            )
        if 'lead_id' in job_cards._fields:
            leads |= job_cards.mapped('lead_id')

        # Test drives linked to leads OR using this vehicle as demo vehicle
        td_dom_parts = [('fleet_vehicle_id', '=', vehicle.id)]
        if leads and 'lead_id' in self.env['automobile.test.drive']._fields:
            td_dom_parts.append(('lead_id', 'in', leads.ids))
        if customer:
            td_dom_parts.append(('partner_id', '=', customer.id))
        td_dom = self._company_domain('automobile.test.drive') + (
            ['|'] * (len(td_dom_parts) - 1) + td_dom_parts
        )
        test_drives = self.env['automobile.test.drive'].sudo().search(td_dom, order='id asc')

        for lead in leads.sorted(key=lambda l: l.id):
            lead_node_id = f'v{vehicle.id}_lead_{lead.id}'
            emp = self._emp(lead.user_id, 'Salesperson')
            nodes.append(self._make_node(
                node_id=lead_node_id,
                category='crm',
                model_label='crm.lead',
                title=lead.name,
                subtitle=f'{lead.team_id.name if lead.team_id else "CRM"} · {lead.stage_id.name if lead.stage_id else ""}'.strip(' ·'),
                status=lead.stage_id.name if lead.stage_id else 'Active',
                status_tone='info',
                date=self._fmt_date(lead.create_date),
                amount=self._fmt_money(lead.expected_revenue, lead.company_currency) if lead.expected_revenue else '',
                res_model='crm.lead',
                res_id=lead.id,
                employees=self._collect_employees([emp]),
                metadata=[
                    {'label': 'Opportunity', 'value': lead.name},
                    {'label': 'Customer', 'value': lead.partner_id.name if lead.partner_id else ''},
                    {'label': 'Stage', 'value': lead.stage_id.name if lead.stage_id else ''},
                    {'label': 'Sales Team', 'value': lead.team_id.name if lead.team_id else ''},
                    {'label': 'Expected Revenue', 'value': self._fmt_money(lead.expected_revenue, lead.company_currency) if lead.expected_revenue else ''},
                ],
            ))

        for td in test_drives:
            td_node_id = f'v{vehicle.id}_td_{td.id}'
            td_children = []
            if td.extra_charge_payment_id:
                td_children.append(
                    self._build_payment_node(
                        td.extra_charge_payment_id,
                        td_node_id,
                        'crm',
                        role_label='Test Drive Billing',
                    )
                )
            emp = self._emp(td.employee_id, 'Test Drive Coordinator')
            nodes.append(self._make_node(
                node_id=td_node_id,
                category='crm',
                model_label='automobile.test.drive',
                title=td.name or f'Test Drive #{td.id}',
                subtitle=f'{td.driven_km:g} km · {td.fleet_vehicle_id.name if td.fleet_vehicle_id else ""}'.strip(' ·'),
                status=self._sel_label(td, 'state'),
                status_tone=self._tone_from_state(td.state),
                date=self._fmt_date(td.scheduled_start if 'scheduled_start' in td._fields else td.create_date),
                res_model='automobile.test.drive',
                res_id=td.id,
                employees=self._collect_employees([emp]),
                metadata=[
                    {'label': 'Test Drive Ref', 'value': td.name},
                    {'label': 'Customer', 'value': td.partner_id.name if td.partner_id else ''},
                    {'label': 'Demo Vehicle', 'value': td.fleet_vehicle_id.name if td.fleet_vehicle_id else ''},
                    {'label': 'Driven KM', 'value': f'{td.driven_km:g} km'},
                    {'label': 'Status', 'value': self._sel_label(td, 'state')},
                ],
                children=td_children,
            ))

        sales_jc_map, sales_standalone, has_trade_in, trade_in_summary = self._build_sales_procedure_nodes(vehicle, so_records)

        for jc in job_cards.sorted(key=lambda j: j.id):
            jc_node_id = f'v{vehicle.id}_jc_{jc.id}'
            emp = self._emp(jc.user_id, 'Sales Consultant')
            nodes.append(self._make_node(
                node_id=jc_node_id,
                category='crm',
                model_label='automobile.job.card',
                title=jc.name or f'Job Card #{jc.id}',
                subtitle=jc.vehicle_product_id.display_name if jc.vehicle_product_id else '',
                status=self._sel_label(jc, 'state'),
                status_tone=self._tone_from_state(jc.state),
                date=self._fmt_date(jc.create_date),
                amount=self._fmt_money(jc.vehicle_list_price, jc.currency_id) if 'vehicle_list_price' in jc._fields and jc.vehicle_list_price else '',
                res_model='automobile.job.card',
                res_id=jc.id,
                employees=self._collect_employees([emp]),
                metadata=[
                    {'label': 'Job Card', 'value': jc.name},
                    {'label': 'Customer', 'value': jc.partner_id.name if jc.partner_id else ''},
                    {'label': 'Variant', 'value': jc.vehicle_product_id.display_name if jc.vehicle_product_id else ''},
                    {'label': 'Status', 'value': self._sel_label(jc, 'state')},
                ],
                children=sales_jc_map.get(jc.id, []),
            ))

        nodes.extend(sales_standalone)

        return {
            'key': 'C',
            'code': 'C',
            'title': 'Sales CRM, Job Card & Procedures',
            'category': 'crm',
            'nodes': nodes,
        }, has_trade_in, trade_in_summary

    @api.model
    def _build_pdi_node(self, pdi, node_prefix, parent_id=False):
        """Build a hierarchy node for an automobile.pdi record and its disposition children."""
        pdi_node_id = f'{node_prefix}_pdi_{pdi.id}'
        pdi_children = []
        if 'repair_order_id' in pdi._fields and pdi.repair_order_id:
            ro = pdi.repair_order_id
            pdi_children.append(self._make_node(
                node_id=f'{pdi_node_id}_ro_{ro.id}',
                parent_id=pdi_node_id,
                category='sales',
                model_label='repair.order',
                title=ro.name,
                subtitle='PDI Failure Repair',
                status=self._sel_label(ro, 'state'),
                status_tone=self._tone_from_state(ro.state),
                res_model='repair.order',
                res_id=ro.id,
            ))
        if 'return_picking_id' in pdi._fields and pdi.return_picking_id:
            rp = pdi.return_picking_id
            pdi_children.append(self._make_node(
                node_id=f'{pdi_node_id}_ret_{rp.id}',
                parent_id=pdi_node_id,
                category='sales',
                model_label='stock.picking',
                title=rp.name,
                subtitle='Vendor Return Picking',
                status=self._sel_label(rp, 'state'),
                status_tone=self._tone_from_state(rp.state),
                res_model='stock.picking',
                res_id=rp.id,
            ))
        if 'replacement_po_id' in pdi._fields and pdi.replacement_po_id:
            rpo = pdi.replacement_po_id
            pdi_children.append(self._make_node(
                node_id=f'{pdi_node_id}_rpo_{rpo.id}',
                parent_id=pdi_node_id,
                category='sales',
                model_label='purchase.order',
                title=rpo.name,
                subtitle='Replacement PO',
                status=self._sel_label(rpo, 'state'),
                status_tone=self._tone_from_state(rpo.state),
                res_model='purchase.order',
                res_id=rpo.id,
            ))
        pdi_emps = self._collect_employees([
            self._emp(pdi.quality_user_id, 'Quality Team'),
            self._emp(pdi.inspector_id, 'Inspector'),
            self._emp(pdi.overridden_by_id, 'Overridden By') if 'overridden_by_id' in pdi._fields else None,
        ])
        return self._make_node(
            node_id=pdi_node_id,
            parent_id=parent_id,
            category='sales',
            model_label='automobile.pdi',
            title=pdi.name or f'PDI #{pdi.id}',
            subtitle='Pre-Delivery Inspection',
            status=self._sel_label(pdi, 'state'),
            status_tone=self._tone_from_state(pdi.state),
            date=self._fmt_date(pdi.create_date),
            res_model='automobile.pdi',
            res_id=pdi.id,
            employees=pdi_emps,
            metadata=[
                {'label': 'PDI Ref', 'value': pdi.name},
                {'label': 'Sales Order', 'value': pdi.sale_order_id.name if pdi.sale_order_id else ''},
                {'label': 'Status', 'value': self._sel_label(pdi, 'state')},
            ],
            children=pdi_children,
        )

    def _build_insurance_node(self, pol, node_prefix, parent_id=False):
        """Build a hierarchy node for an automobile.insurance.policy record."""
        pol_node_id = f'{node_prefix}_ins_{pol.id}'
        pol_children = []
        if pol.vendor_bill_id and pol.vendor_bill_id.state != 'cancel':
            pol_children = self._build_invoice_and_payment_nodes(
                pol.vendor_bill_id,
                pol_node_id,
                'sales',
                role_label='Insurer Billing',
            )
        pol_emps = self._collect_employees([
            self._emp(pol.user_id, 'Insurance Officer'),
            self._emp(pol.agent_id, 'Agent') if 'agent_id' in pol._fields and pol.agent_id and pol.agent_id._name == 'res.users' else None,
        ])
        validity = f'{self._fmt_date(pol.start_date)} – {self._fmt_date(pol.expiry_date)}' if (pol.start_date or pol.expiry_date) else ''
        prem = pol.customer_amount if 'customer_amount' in pol._fields else (pol.payable_amount if 'payable_amount' in pol._fields else 0.0)
        return self._make_node(
            node_id=pol_node_id,
            parent_id=parent_id,
            category='sales',
            model_label='automobile.insurance.policy',
            title=pol.policy_number or pol.name or f'Policy #{pol.id}',
            subtitle=pol.insurance_company_id.name if pol.insurance_company_id else 'Insurance Policy',
            reference=pol.name or '',
            status=self._sel_label(pol, 'state'),
            status_tone=self._tone_from_state(pol.state),
            date=validity,
            amount=self._fmt_money(prem, pol.currency_id) if prem else '',
            res_model='automobile.insurance.policy',
            res_id=pol.id,
            employees=pol_emps,
            metadata=[
                {'label': 'Policy Ref', 'value': pol.name},
                {'label': 'Policy Number', 'value': pol.policy_number or ''},
                {'label': 'Insurer', 'value': pol.insurance_company_id.name if pol.insurance_company_id else ''},
                {'label': 'Coverage Dates', 'value': validity},
                {'label': 'Premium', 'value': self._fmt_money(prem, pol.currency_id) if prem else ''},
                {'label': 'Status', 'value': self._sel_label(pol, 'state')},
            ],
            children=pol_children,
        )

    def _build_rto_node(self, rto, node_prefix, parent_id=False):
        """Build an RTO registration node with road tax, fancy number, and license plate/repair children."""
        rto_node_id = f'{node_prefix}_rto_{rto.id}'
        rto_children = []

        if rto.road_tax_payment_id:
            rto_children.append(
                self._build_payment_node(
                    rto.road_tax_payment_id,
                    rto_node_id,
                    'sales',
                    role_label='RTO Road Tax',
                )
            )

        if rto.fancy_number_id:
            fn = rto.fancy_number_id
            rto_children.append(self._make_node(
                node_id=f'{rto_node_id}_fancy_{fn.id}',
                parent_id=rto_node_id,
                category='sales',
                model_label='automobile.fancy.number',
                title=fn.allotted_number or fn.fancy_requested_no or fn.name,
                subtitle=f'Fancy / Choice Number · {fn.name}',
                reference=fn.fancy_booking_ref or '',
                status=self._sel_label(fn, 'state'),
                status_tone=self._tone_from_state(fn.state),
                amount=self._fmt_money(fn.fancy_number_fee, fn.currency_id) if fn.fancy_number_fee else '',
                res_model='automobile.fancy.number',
                res_id=fn.id,
                metadata=[
                    {'label': 'Request Ref', 'value': fn.name},
                    {'label': 'Requested No.', 'value': fn.fancy_requested_no or ''},
                    {'label': 'Allotted No.', 'value': fn.allotted_number or ''},
                    {'label': 'Booking Ref', 'value': fn.fancy_booking_ref or ''},
                    {'label': 'Fee', 'value': self._fmt_money(fn.fancy_number_fee, fn.currency_id) if fn.fancy_number_fee else ''},
                    {'label': 'Paid By', 'value': self._sel_label(fn, 'fancy_fee_paid_by')},
                    {'label': 'Status', 'value': self._sel_label(fn, 'state')},
                ],
            ))

        if rto.license_plate_id:
            lp = rto.license_plate_id
            lp_node_id = f'{rto_node_id}_plate_{lp.id}'
            lp_children = []
            if 'repair_order_id' in lp._fields and lp.repair_order_id:
                ro = lp.repair_order_id
                lp_children.append(self._make_node(
                    node_id=f'{lp_node_id}_ro_{ro.id}',
                    parent_id=lp_node_id,
                    category='sales',
                    model_label='repair.order',
                    title=ro.name,
                    subtitle='Number Plate Fixing Repair Order',
                    status=self._sel_label(ro, 'state'),
                    status_tone=self._tone_from_state(ro.state),
                    date=self._fmt_date(ro.create_date),
                    res_model='repair.order',
                    res_id=ro.id,
                    metadata=[
                        {'label': 'Repair Order', 'value': ro.name},
                        {'label': 'License Plate', 'value': lp.name or ''},
                        {'label': 'Status', 'value': self._sel_label(ro, 'state')},
                    ],
                ))
            hsrp_pos = self.env['purchase.order'].sudo().search(
                self._company_domain('purchase.order') + [('automobile_license_plate_id', '=', lp.id)]
            )
            for hpo in hsrp_pos:
                hpo_node_id = f'{lp_node_id}_po_{hpo.id}'
                lp_children.append(self._make_node(
                    node_id=hpo_node_id,
                    parent_id=lp_node_id,
                    category='sales',
                    model_label='purchase.order',
                    title=hpo.name,
                    subtitle=f'HSRP PO · {hpo.partner_id.name if hpo.partner_id else ""}',
                    status=self._sel_label(hpo, 'state'),
                    status_tone=self._tone_from_state(hpo.state),
                    amount=self._fmt_money(hpo.amount_total, hpo.currency_id),
                    res_model='purchase.order',
                    res_id=hpo.id,
                    children=self._build_invoice_and_payment_nodes(
                        hpo.invoice_ids.filtered(lambda m: m.state != 'cancel'),
                        hpo_node_id,
                        'sales',
                        role_label='HSRP Billing',
                    ),
                ))
            rto_children.append(self._make_node(
                node_id=lp_node_id,
                parent_id=rto_node_id,
                category='sales',
                model_label='automobile.license.plate',
                title=lp.name or f'HSRP #{lp.id}',
                subtitle='Number Plate (HSRP)',
                status=self._sel_label(lp, 'state'),
                status_tone=self._tone_from_state(lp.state),
                res_model='automobile.license.plate',
                res_id=lp.id,
                children=lp_children,
            ))

        rto_emp = self._emp(rto.rto_user_id, 'RTO Officer')
        return self._make_node(
            node_id=rto_node_id,
            parent_id=parent_id,
            category='sales',
            model_label='automobile.rto.registration',
            title=rto.perm_reg_no or rto.name or f'RTO #{rto.id}',
            subtitle=rto.rto_office or 'RTO Registration',
            reference=rto.name or '',
            status=self._sel_label(rto, 'state'),
            status_tone=self._tone_from_state(rto.state),
            date=self._fmt_date(rto.create_date),
            res_model='automobile.rto.registration',
            res_id=rto.id,
            employees=self._collect_employees([rto_emp]),
            metadata=[
                {'label': 'RTO Ref', 'value': rto.name},
                {'label': 'Permanent Reg No.', 'value': rto.perm_reg_no or ''},
                {'label': 'RTO Office', 'value': rto.rto_office or ''},
                {'label': 'RC Book Status', 'value': self._sel_label(rto, 'rc_state') if 'rc_state' in rto._fields else ''},
                {'label': 'Status', 'value': self._sel_label(rto, 'state')},
            ],
            children=rto_children,
        )

    def _build_sales_procedure_nodes(self, vehicle, so_records):
        """Build Sales Order & Procedures nodes grouped by Job Card ID, plus standalone nodes."""
        nodes = []
        has_trade_in = False
        trade_in_summary = ''

        all_pdis = so_records.mapped('pdi_ids') | self.env['automobile.pdi'].sudo().search(
            self._company_domain('automobile.pdi') + [('fleet_vehicle_id', '=', vehicle.id)]
        )
        all_policies = so_records.mapped('insurance_policy_ids') | self.env['automobile.insurance.policy'].sudo().search(
            self._company_domain('automobile.insurance.policy') + [('fleet_vehicle_id', '=', vehicle.id)]
        )
        all_rtos = self.env['automobile.rto.registration'].sudo().search(
            self._company_domain('automobile.rto.registration') + [
                '|', ('fleet_vehicle_id', '=', vehicle.id), ('sale_order_id', 'in', so_records.ids),
            ],
            order='id asc',
        )
        used_pdi_ids = set()
        used_policy_ids = set()
        used_rto_ids = set()

        so_to_jc = {}
        unmapped_sos = self.env['sale.order'].sudo()
        for so in so_records:
            jc = so.job_card_id if 'job_card_id' in so._fields else False
            if jc:
                so_to_jc[so.id] = jc
            else:
                unmapped_sos |= so
        if unmapped_sos:
            linked_jcs = self.env['automobile.job.card'].sudo().search(
                self._company_domain('automobile.job.card') + [('sale_order_ids', 'in', unmapped_sos.ids)],
                order='id asc',
            )
            for jc in linked_jcs:
                for so in jc.sale_order_ids:
                    if so.id in unmapped_sos.ids and so.id not in so_to_jc:
                        so_to_jc[so.id] = jc

        jc_groups = {}
        for so in so_records.sorted(key=lambda s: s.id):
            jc = so_to_jc.get(so.id)
            so_parent_id = f'v{vehicle.id}_jc_{jc.id}' if jc else False
            so_node_id = f'v{vehicle.id}_so_{so.id}'
            so_children = self._build_invoice_and_payment_nodes(
                so.invoice_ids.filtered(lambda m: m.state != 'cancel'),
                so_node_id,
                'sales',
                role_label='Billing / Accounts',
            )

            # PDI under Sale Order
            so_pdis = all_pdis.filtered(lambda p: p.sale_order_id == so or p in so.pdi_ids)
            for pdi in so_pdis.sorted(key=lambda p: p.id):
                used_pdi_ids.add(pdi.id)
                so_children.append(self._build_pdi_node(pdi, so_node_id, parent_id=so_node_id))

            # Insurance under Sale Order
            so_policies = all_policies.filtered(lambda p: p.sale_order_id == so or p in so.insurance_policy_ids)
            for pol in so_policies.sorted(key=lambda p: p.id):
                used_policy_ids.add(pol.id)
                so_children.append(self._build_insurance_node(pol, so_node_id, parent_id=so_node_id))

            # RTO under Sale Order
            so_rtos = all_rtos.filtered(lambda r: r.sale_order_id == so)
            for rto in so_rtos.sorted(key=lambda r: r.id):
                used_rto_ids.add(rto.id)
                so_children.append(self._build_rto_node(rto, so_node_id, parent_id=so_node_id))

            so_emps = self._collect_employees([
                self._emp(so.user_id, 'Salesperson'),
                self._emp(so.manager_approved_by_id, 'Sales Manager') if 'manager_approved_by_id' in so._fields else None,
            ])
            stage_label = self._sel_label(so, 'automobile_stage') if 'automobile_stage' in so._fields and so.automobile_stage else self._sel_label(so, 'state')
            so_node = self._make_node(
                node_id=so_node_id,
                parent_id=so_parent_id,
                category='sales',
                model_label='sale.order',
                title=so.name,
                subtitle=so.partner_id.name if so.partner_id else '',
                status=stage_label,
                status_tone=self._tone_from_state(so.automobile_stage if 'automobile_stage' in so._fields and so.automobile_stage else so.state),
                date=self._fmt_date(so.date_order),
                amount=self._fmt_money(so.amount_total, so.currency_id),
                res_model='sale.order',
                res_id=so.id,
                employees=so_emps,
                metadata=[
                    {'label': 'Sales Order', 'value': so.name},
                    {'label': 'Customer', 'value': so.partner_id.name if so.partner_id else ''},
                    {'label': 'Order Date', 'value': self._fmt_date(so.date_order)},
                    {'label': 'Total Amount', 'value': self._fmt_money(so.amount_total, so.currency_id)},
                    {'label': 'Stage', 'value': stage_label},
                ],
                children=so_children,
            )
            if jc:
                jc_groups.setdefault(jc.id, []).append(so_node)
            else:
                nodes.append(so_node)

        # Trade-In (conditional)
        trade_ins = (so_records.mapped('trade_in_id') | so_records.mapped('trade_in_ids')).filtered(lambda t: t)
        for ti in trade_ins.sorted(key=lambda t: t.id):
            has_trade_in = True
            trade_in_summary = f'{ti.name} ({self._fmt_money(ti.assessed_value or ti.expected_price, ti.currency_id)})'
            ti_emps = self._collect_employees([
                self._emp(ti.trade_employee_id, 'Trade-In Evaluator'),
                self._emp(ti.inspector_id, 'Inspector'),
            ])
            nodes.append(self._make_node(
                node_id=f'v{vehicle.id}_so_ti_{ti.id}',
                category='sales',
                model_label='automobile.trade.in',
                title=ti.name or f'Trade-In #{ti.id}',
                subtitle=ti.fleet_vehicle_id.name if ti.fleet_vehicle_id else 'Exchange Vehicle',
                status=self._sel_label(ti, 'state'),
                status_tone=self._tone_from_state(ti.state),
                date=self._fmt_date(ti.create_date),
                amount=self._fmt_money(ti.assessed_value or ti.expected_price, ti.currency_id),
                res_model='automobile.trade.in',
                res_id=ti.id,
                employees=ti_emps,
                metadata=[
                    {'label': 'Trade-In Ref', 'value': ti.name},
                    {'label': 'Exchange Vehicle', 'value': ti.fleet_vehicle_id.name if ti.fleet_vehicle_id else ''},
                    {'label': 'Approved Valuation', 'value': self._fmt_money(ti.assessed_value, ti.currency_id)},
                    {'label': 'Status', 'value': self._sel_label(ti, 'state')},
                ],
            ))

        # Standalone PDI / Insurance / RTO linked to vehicle without a Sale Order
        for pdi in all_pdis.filtered(lambda p: p.id not in used_pdi_ids).sorted(key=lambda p: p.id):
            nodes.append(self._build_pdi_node(pdi, f'v{vehicle.id}'))

        for pol in all_policies.filtered(lambda p: p.id not in used_policy_ids).sorted(key=lambda p: p.id):
            nodes.append(self._build_insurance_node(pol, f'v{vehicle.id}'))

        for rto in all_rtos.filtered(lambda r: r.id not in used_rto_ids).sorted(key=lambda r: r.id):
            nodes.append(self._build_rto_node(rto, f'v{vehicle.id}'))

        # Delivery Pickings
        if so_records:
            deliveries = self.env['stock.picking'].sudo().search(
                self._company_domain('stock.picking') + [
                    ('sale_id', 'in', so_records.ids),
                    ('is_automobile_delivery', '=', True),
                ],
                order='id asc',
            )
            for dlv in deliveries:
                dlv_emp = self._emp(dlv.user_id, 'Delivery Responsible')
                nodes.append(self._make_node(
                    node_id=f'v{vehicle.id}_dlv_{dlv.id}',
                    category='sales',
                    model_label='stock.picking',
                    title=dlv.name,
                    subtitle='Customer Vehicle Delivery',
                    status=self._sel_label(dlv, 'state'),
                    status_tone=self._tone_from_state(dlv.state),
                    date=self._fmt_date(dlv.date_done or dlv.scheduled_date),
                    res_model='stock.picking',
                    res_id=dlv.id,
                    employees=self._collect_employees([dlv_emp]),
                    metadata=[
                        {'label': 'Delivery Order', 'value': dlv.name},
                        {'label': 'Customer', 'value': dlv.partner_id.name if dlv.partner_id else ''},
                        {'label': 'Delivery Date', 'value': self._fmt_date(dlv.date_done or dlv.scheduled_date)},
                        {'label': 'Status', 'value': self._sel_label(dlv, 'state')},
                    ],
                ))

        return jc_groups, nodes, has_trade_in, trade_in_summary

    @api.model
    def _build_branch_e_service(self, vehicle):
        nodes = []

        # 1. Free Service Milestones
        free_services = self.env['automobile.vehicle.free.service'].sudo().search(
            [('vehicle_id', '=', vehicle.id)],
            order='sequence asc, id asc',
        )
        for fs in free_services:
            nodes.append(self._make_node(
                node_id=f'v{vehicle.id}_fs_{fs.id}',
                category='service',
                model_label='automobile.vehicle.free.service',
                title=fs.service_plan_id.name if fs.service_plan_id else f'Free Service #{fs.id}',
                subtitle='Free Service Milestone',
                status='Completed' if fs.is_done else 'Pending',
                status_tone='success' if fs.is_done else 'warning',
                date=self._fmt_date(fs.done_date or fs.planned_date),
                res_model='automobile.vehicle.free.service',
                res_id=fs.id,
                metadata=[
                    {'label': 'Service Plan', 'value': fs.service_plan_id.name if fs.service_plan_id else ''},
                    {'label': 'Planned Date', 'value': self._fmt_date(fs.planned_date)},
                    {'label': 'Done Date', 'value': self._fmt_date(fs.done_date)},
                    {'label': 'Status', 'value': 'Completed' if fs.is_done else 'Pending'},
                ],
            ))

        # 2. Service Appointments
        appts = self.env['automobile.service.appointment'].sudo().search(
            self._company_domain('automobile.service.appointment') + [('fleet_vehicle_id', '=', vehicle.id)],
            order='id asc',
        )
        for appt in appts:
            emp = self._emp(appt.advisor_id if 'advisor_id' in appt._fields else appt.create_uid, 'Service Advisor')
            nodes.append(self._make_node(
                node_id=f'v{vehicle.id}_appt_{appt.id}',
                category='service',
                model_label='automobile.service.appointment',
                title=appt.name or f'Appointment #{appt.id}',
                subtitle='Service Appointment',
                status=self._sel_label(appt, 'state'),
                status_tone=self._tone_from_state(appt.state),
                date=self._fmt_date(appt.appointment_date if 'appointment_date' in appt._fields else appt.create_date),
                res_model='automobile.service.appointment',
                res_id=appt.id,
                employees=self._collect_employees([emp]),
            ))

        # 3. Service Job Cards (grouped per visit)
        sjcs = self.env['automobile.service.job.card'].sudo().search(
            self._company_domain('automobile.service.job.card') + [('fleet_vehicle_id', '=', vehicle.id)],
            order='id asc',
        )
        for sjc in sjcs:
            sjc_node_id = f'v{vehicle.id}_sjc_{sjc.id}'
            sjc_children = []

            # Inspections
            for insp in sjc.inspection_ids.sorted(key=lambda i: i.id):
                insp_type = self._sel_label(insp, 'inspection_type')
                attempt = f' (Attempt #{insp.attempt_number})' if insp.attempt_number and insp.attempt_number > 1 else ''
                insp_emps = self._collect_employees([
                    self._emp(insp.quality_user_id, 'Quality Team'),
                    self._emp(insp.technician_id, 'Technician'),
                    self._emp(insp.inspector_id, 'Inspector'),
                ])
                sjc_children.append(self._make_node(
                    node_id=f'{sjc_node_id}_insp_{insp.id}',
                    parent_id=sjc_node_id,
                    category='service',
                    model_label='automobile.service.inspection',
                    title=f'{insp.name or insp_type}{attempt}',
                    subtitle=insp_type,
                    status=self._sel_label(insp, 'state'),
                    status_tone=self._tone_from_state(insp.state),
                    date=self._fmt_date(insp.create_date),
                    res_model='automobile.service.inspection',
                    res_id=insp.id,
                    employees=insp_emps,
                ))

            # Approvals
            for appr in sjc.approval_ids.sorted(key=lambda a: a.id):
                appr_emps = self._collect_employees([
                    self._emp(appr.requested_by_id, 'Requested By'),
                    self._emp(appr.approver_user_id, 'Approver'),
                ])
                sjc_children.append(self._make_node(
                    node_id=f'{sjc_node_id}_appr_{appr.id}',
                    parent_id=sjc_node_id,
                    category='service',
                    model_label='automobile.service.approval',
                    title=self._sel_label(appr, 'approval_scope') or appr.display_name or f'Approval #{appr.id}',
                    subtitle=f'Service Approval (Rev #{appr.revision_number})' if 'revision_number' in appr._fields and appr.revision_number else 'Service Approval',
                    status=self._sel_label(appr, 'state'),
                    status_tone=self._tone_from_state(appr.state),
                    date=self._fmt_date(appr.create_date),
                    res_model='automobile.service.approval',
                    res_id=appr.id,
                    employees=appr_emps,
                ))

            # Repair Orders & Invoices / Payments
            ro_invoices = self.env['account.move'].sudo()
            for ro in sjc.repair_order_ids.sorted(key=lambda r: r.id):
                ro_node_id = f'{sjc_node_id}_ro_{ro.id}'
                ro_emps = [self._emp(ro.repair_employee_id, 'Repair Employee')]
                for job in ro.service_job_line_ids:
                    ro_emps.append(self._emp(job.assigned_employee_id, 'Assigned Technician'))
                    ro_emps.append(self._emp(job.completed_by_id, 'Completed By'))
                ro_inv = ro.invoice_ids.filtered(lambda m: m.state != 'cancel')
                ro_invoices |= ro_inv
                ro_children = self._build_invoice_and_payment_nodes(
                    ro_inv, ro_node_id, 'service', role_label='Service Billing'
                )
                sjc_children.append(self._make_node(
                    node_id=ro_node_id,
                    parent_id=sjc_node_id,
                    category='service',
                    model_label='repair.order',
                    title=ro.name,
                    subtitle='Workshop Repair Order',
                    status=self._sel_label(ro, 'state'),
                    status_tone=self._tone_from_state(ro.state),
                    date=self._fmt_date(ro.schedule_date if 'schedule_date' in ro._fields else ro.create_date),
                    res_model='repair.order',
                    res_id=ro.id,
                    employees=self._collect_employees(ro_emps),
                    children=ro_children,
                ))

            extra_inv = (sjc.invoice_ids - ro_invoices).filtered(lambda m: m.state != 'cancel')
            if extra_inv:
                sjc_children.extend(
                    self._build_invoice_and_payment_nodes(
                        extra_inv, sjc_node_id, 'service', role_label='Service Billing'
                    )
                )

            sjc_emps = self._collect_employees([
                self._emp(sjc.advisor_id, 'Service Advisor'),
                self._emp(sjc.technician_id, 'Technician'),
                self._emp(sjc.repair_employee_id, 'Repair Employee'),
                self._emp(sjc.supervisor_id, 'Supervisor'),
                self._emp(sjc.credit_approved_by_id, 'Credit Approved By'),
            ])
            nodes.append(self._make_node(
                node_id=sjc_node_id,
                category='service',
                model_label='automobile.service.job.card',
                title=sjc.name or f'Service Job Card #{sjc.id}',
                subtitle=sjc.partner_id.name if sjc.partner_id else 'Service Visit',
                status=self._sel_label(sjc, 'state'),
                status_tone=self._tone_from_state(sjc.state),
                date=self._fmt_date(sjc.create_date),
                amount=self._fmt_money(sjc.amount_total, sjc.currency_id) if 'amount_total' in sjc._fields and sjc.amount_total else '',
                res_model='automobile.service.job.card',
                res_id=sjc.id,
                employees=sjc_emps,
                metadata=[
                    {'label': 'Service Job Card', 'value': sjc.name},
                    {'label': 'Customer', 'value': sjc.partner_id.name if sjc.partner_id else ''},
                    {'label': 'Status', 'value': self._sel_label(sjc, 'state')},
                ],
                children=sjc_children,
            ))

        return {
            'key': 'D',
            'code': 'D',
            'title': 'After-Sales Service',
            'category': 'service',
            'nodes': nodes,
        }

    def _build_branch_f_documents(self, vehicle, so_records):
        """Collect all vehicle-related documents, binary papers, and ir.attachment records."""
        nodes = []
        seen_att_ids = set()

        def _add_attachment_node(att, doc_category, source_label, res_model=False, res_id=False):
            if not att or att.id in seen_att_ids:
                return
            seen_att_ids.add(att.id)
            fname = att.name or f'Attachment #{att.id}'
            nodes.append(self._make_node(
                node_id=f'v{vehicle.id}_doc_att_{att.id}',
                category='documents',
                model_label=doc_category,
                title=fname,
                subtitle=source_label,
                status=att.mimetype or 'Document',
                status_tone='info',
                date=self._fmt_date(att.create_date),
                res_model=res_model or 'ir.attachment',
                res_id=res_id or att.id,
                download_url=f'/web/content/{att.id}?download=true',
                metadata=[
                    {'label': 'Document', 'value': fname},
                    {'label': 'Category', 'value': doc_category},
                    {'label': 'Source', 'value': source_label},
                    {'label': 'Type', 'value': att.mimetype or ''},
                    {'label': 'Uploaded On', 'value': self._fmt_date(att.create_date)},
                ],
            ))

        def _add_binary_node(rec, field_name, filename_field, doc_category, default_title, source_label):
            if field_name not in rec._fields or not rec[field_name]:
                return
            fname = (rec[filename_field] if filename_field and filename_field in rec._fields else '') or default_title
            safe_fname = fname.replace('/', '_')
            nodes.append(self._make_node(
                node_id=f'v{vehicle.id}_doc_{rec._name.replace(".", "_")}_{rec.id}_{field_name}',
                category='documents',
                model_label=doc_category,
                title=fname,
                subtitle=source_label,
                status='Uploaded',
                status_tone='success',
                date=self._fmt_date(rec.write_date or rec.create_date),
                res_model=rec._name,
                res_id=rec.id,
                download_url=f'/web/content/{rec._name}/{rec.id}/{field_name}/{safe_fname}?download=true',
                metadata=[
                    {'label': 'Document', 'value': fname},
                    {'label': 'Category', 'value': doc_category},
                    {'label': 'Source', 'value': source_label},
                    {'label': 'Record', 'value': rec.display_name or ''},
                ],
            ))

        # 1. Insurance Policies
        policies = so_records.mapped('insurance_policy_ids') | self.env['automobile.insurance.policy'].sudo().search(
            self._company_domain('automobile.insurance.policy') + [('fleet_vehicle_id', '=', vehicle.id)]
        )
        for pol in policies.sorted(key=lambda p: p.id):
            pol_label = f'Insurance · {pol.policy_number or pol.name or pol.id}'
            if 'policy_attachment_ids' in pol._fields:
                for att in pol.policy_attachment_ids:
                    _add_attachment_node(att, 'Insurance', pol_label, 'automobile.insurance.policy', pol.id)

        # 2. RTO Registrations, Road Tax Papers, ID Proofs, Fancy Number, HSRP Plate
        rtos = self.env['automobile.rto.registration'].sudo().search(
            self._company_domain('automobile.rto.registration') + [
                '|', ('fleet_vehicle_id', '=', vehicle.id), ('sale_order_id', 'in', so_records.ids),
            ],
            order='id asc',
        )
        for rto in rtos:
            rto_label = f'RTO · {rto.perm_reg_no or rto.name or rto.id}'
            _add_binary_node(rto, 'rto_application_pdf', 'rto_application_filename', 'RTO Application', f'RTO_Application_{rto.name or rto.id}.pdf', rto_label)
            _add_binary_node(rto, 'insurance_policy_pdf', 'insurance_policy_filename', 'Insurance', f'Insurance_Policy_{rto.name or rto.id}.pdf', rto_label)
            _add_binary_node(rto, 'road_tax_request_receipt_pdf', 'road_tax_request_receipt_filename', 'Road Tax Paper', f'Road_Tax_Request_{rto.name or rto.id}.pdf', rto_label)
            _add_binary_node(rto, 'road_tax_paid_receipt_pdf', 'road_tax_paid_receipt_filename', 'Road Tax Paper', f'Road_Tax_Paid_Receipt_{rto.name or rto.id}.pdf', rto_label)
            if 'attachment_ids' in rto._fields:
                for att in rto.attachment_ids:
                    _add_attachment_node(att, 'ID Proof', rto_label, 'automobile.rto.registration', rto.id)
            if rto.fancy_number_id:
                fn = rto.fancy_number_id
                _add_binary_node(fn, 'fancy_allotment_doc', 'fancy_allotment_filename', 'Fancy Number', f'Fancy_Allotment_{fn.name or fn.id}.pdf', f'Fancy Number · {fn.name}')
            if rto.license_plate_id:
                lp = rto.license_plate_id
                _add_binary_node(lp, 'plate_fitment_photo', False, 'HSRP Plate', f'Plate_Fitment_{lp.name or lp.id}.jpg', f'Number Plate · {lp.name or lp.id}')

        # 3. Direct ir.attachment records on Vehicle, SO, PDI, Insurance, RTO
        related_targets = [[('res_model', '=', 'fleet.vehicle'), ('res_id', '=', vehicle.id)]]
        if so_records:
            related_targets.append([('res_model', '=', 'sale.order'), ('res_id', 'in', so_records.ids)])
        if policies:
            related_targets.append([('res_model', '=', 'automobile.insurance.policy'), ('res_id', 'in', policies.ids)])
        if rtos:
            related_targets.append([('res_model', '=', 'automobile.rto.registration'), ('res_id', 'in', rtos.ids)])
        pdis = so_records.mapped('pdi_ids') | self.env['automobile.pdi'].sudo().search(
            self._company_domain('automobile.pdi') + [('fleet_vehicle_id', '=', vehicle.id)]
        )
        if pdis:
            related_targets.append([('res_model', '=', 'automobile.pdi'), ('res_id', 'in', pdis.ids)])

        or_domain = []
        for idx, part in enumerate(related_targets):
            if idx > 0:
                or_domain = ['|'] + or_domain + part
            else:
                or_domain = list(part)

        model_source_map = {
            'fleet.vehicle': 'Vehicle Attachment',
            'sale.order': 'Sales Order Attachment',
            'automobile.insurance.policy': 'Insurance Attachment',
            'automobile.rto.registration': 'RTO Attachment',
            'automobile.pdi': 'PDI Attachment',
        }
        if or_domain:
            direct_atts = self.env['ir.attachment'].sudo().search(
                or_domain + [('type', '=', 'binary')],
                order='id asc',
            )
            for att in direct_atts:
                label = model_source_map.get(att.res_model, 'Attachment')
                _add_attachment_node(att, label, f'{label} ({att.res_model})', att.res_model, att.res_id)

        return {
            'key': 'E',
            'code': 'E',
            'title': 'Documents',
            'category': 'documents',
            'nodes': nodes,
        }

    # ------------------------------------------------------------------
    # Main Tree Assembly Endpoint
    # ------------------------------------------------------------------

    @api.model
    def _build_vehicle_tree(self, vehicle, customer=None):
        so_records = self.env['sale.order'].sudo().search(
            self._company_domain('sale.order') + [('fleet_vehicle_id', '=', vehicle.id)],
            order='id asc',
        )
        branch_a = self._build_branch_a_purchase(vehicle)
        branch_b = self._build_branch_b_stock(vehicle)
        branch_c, has_trade_in, trade_in_summary = self._build_branch_c_crm(vehicle, so_records, customer=customer)
        branch_e = self._build_branch_e_service(vehicle)
        branch_f = self._build_branch_f_documents(vehicle, so_records)

        role_label = self._sel_label(vehicle, 'vehicle_role') if 'vehicle_role' in vehicle._fields else ''
        v_emps = self._collect_employees([
            self._emp(vehicle.manager_id, 'Fleet Manager') if vehicle.manager_id else None,
        ])
        vehicle_node = self._make_node(
            node_id=f'vehicle_{vehicle.id}',
            category='vehicle',
            model_label='fleet.vehicle',
            title=vehicle.name or (vehicle.model_id.name if vehicle.model_id else f'Vehicle #{vehicle.id}'),
            subtitle=vehicle.vin_sn or vehicle.license_plate or 'No VIN / Plate',
            reference=vehicle.license_plate or '',
            status=vehicle.state_id.name if vehicle.state_id else (role_label or 'Active'),
            status_tone=self._tone_from_state(vehicle.state_id.name if vehicle.state_id else ''),
            res_model='fleet.vehicle',
            res_id=vehicle.id,
            employees=v_emps,
            metadata=[
                {'label': 'Vehicle', 'value': vehicle.name},
                {'label': 'Model', 'value': vehicle.model_id.name if vehicle.model_id else ''},
                {'label': 'VIN / Chassis No.', 'value': vehicle.vin_sn or ''},
                {'label': 'Engine No.', 'value': vehicle.engine_number or '' if 'engine_number' in vehicle._fields else ''},
                {'label': 'License Plate', 'value': vehicle.license_plate or ''},
                {'label': 'Vehicle Role', 'value': role_label},
                {'label': 'Fleet Status', 'value': vehicle.state_id.name if vehicle.state_id else ''},
                {'label': 'Lot / Serial', 'value': vehicle.lot_id.name if vehicle.lot_id else ''},
            ],
        )
        return {
            'vehicle_id': vehicle.id,
            'vehicle_node': vehicle_node,
            'has_trade_in': has_trade_in,
            'trade_in_summary': trade_in_summary,
            'branches': [branch_a, branch_b, branch_c, branch_e, branch_f],
        }

    @api.model
    def _build_unallocated_customer_tree(self, partner):
        """Show pre-VIN CRM / Job Card / Automobile Sales Order records for a customer without VIN yet."""
        so_domain = self._company_domain('sale.order') + [
            ('partner_id', '=', partner.id),
            ('fleet_vehicle_id', '=', False),
        ]
        if 'is_automobile_order' in self.env['sale.order']._fields:
            so_domain.append(('is_automobile_order', '=', True))
        so_records = self.env['sale.order'].sudo().search(so_domain, order='id asc')

        jc_domain = self._company_domain('automobile.job.card') + [
            ('partner_id', '=', partner.id),
            ('sale_order_ids', '=', False),
        ]
        if 'fleet_vehicle_id' in self.env['automobile.job.card']._fields:
            jc_domain.append(('fleet_vehicle_id', '=', False))
        jcs = self.env['automobile.job.card'].sudo().search(jc_domain, order='id asc')

        if not so_records and not jcs:
            return None

        dummy_vehicle = self.env['fleet.vehicle'].sudo()
        branch_c, has_trade_in, trade_in_summary = self._build_branch_c_crm(dummy_vehicle, so_records, customer=None)
        if not branch_c['nodes']:
            return None

        placeholder_node = self._make_node(
            node_id=f'unallocated_partner_{partner.id}',
            category='vehicle',
            model_label='res.partner',
            title='Unallocated Sales Flow (Pre-VIN)',
            subtitle='Orders / Leads without assigned Fleet VIN yet',
            status='Pre-VIN',
            status_tone='warning',
            res_model='res.partner',
            res_id=partner.id,
        )
        return {
            'vehicle_id': 0,
            'vehicle_node': placeholder_node,
            'has_trade_in': has_trade_in,
            'trade_in_summary': trade_in_summary,
            'branches': [
                {'key': 'A', 'code': 'A', 'title': 'Purchase History', 'category': 'purchase', 'nodes': []},
                {'key': 'B', 'code': 'B', 'title': 'Stock Movements', 'category': 'stock', 'nodes': []},
                branch_c,
                {'key': 'D', 'code': 'D', 'title': 'After-Sales Service', 'category': 'service', 'nodes': []},
                {'key': 'E', 'code': 'E', 'title': 'Documents', 'category': 'documents', 'nodes': []},
            ],
        }

    @api.model
    def get_hierarchy_data(self, partner_id=False, vehicle_id=False):
        self._check_hierarchy_access()
        Partner = self.env['res.partner'].sudo()
        FleetVehicle = self.env['fleet.vehicle'].sudo()

        partner = Partner.browse(int(partner_id)) if partner_id else Partner
        if partner and not partner.exists():
            partner = Partner

        vehicle = FleetVehicle.browse(int(vehicle_id)) if vehicle_id else FleetVehicle
        if vehicle and not vehicle.exists():
            vehicle = FleetVehicle

        if not partner and vehicle:
            partner = self._resolve_vehicle_customer(vehicle)

        # Available vehicles for the customer filter switcher
        if partner:
            v_ids = self._get_customer_vehicle_ids(partner)
            filter_vehicles_rs = FleetVehicle.browse(v_ids).exists().sorted(key=lambda v: v.id, reverse=True)
        elif vehicle:
            filter_vehicles_rs = vehicle
        else:
            filter_vehicles_rs = FleetVehicle

        filter_vehicles = [self._serialize_vehicle_option(v) for v in filter_vehicles_rs]

        # Determine target vehicles to render
        trees = []
        if vehicle:
            trees.append(self._build_vehicle_tree(vehicle, customer=partner))
        elif partner:
            for fv in filter_vehicles_rs:
                trees.append(self._build_vehicle_tree(fv, customer=partner))
            unalloc = self._build_unallocated_customer_tree(partner)
            if unalloc:
                trees.append(unalloc)

        customer_node = None
        if partner:
            customer_node = self._make_node(
                node_id=f'customer_{partner.id}',
                category='customer',
                model_label='res.partner',
                title=partner.name,
                subtitle=partner.phone or partner.email or partner.city or 'Customer',
                status=f'{len(filter_vehicles_rs)} Vehicle(s)',
                status_tone='info',
                res_model='res.partner',
                res_id=partner.id,
                metadata=[
                    {'label': 'Customer', 'value': partner.name},
                    {'label': 'Phone', 'value': partner.phone or ''},
                    {'label': 'Email', 'value': partner.email or ''},
                    {'label': 'City', 'value': partner.city or ''},
                    {'label': 'VAT / Tax ID', 'value': partner.vat or ''},
                ],
            )

        return {
            'customer_node': customer_node,
            'filter_vehicles': filter_vehicles,
            'trees': trees,
        }

    @api.model
    def get_lifecycle_report_data(self, vehicle_id):
        """Return structured lifecycle dossier data for the QWeb PDF report."""
        self._check_hierarchy_access()
        vehicle = self.env['fleet.vehicle'].sudo().browse(vehicle_id)
        if not vehicle.exists():
            return {'vehicle': {}, 'branches': []}
        customer = self._resolve_vehicle_customer(vehicle)
        tree = self._build_vehicle_tree(vehicle, customer=customer)
        vehicle_info = {
            'name': vehicle.display_name or vehicle.name,
            'vin_sn': vehicle.vin_sn or '',
            'engine_number': vehicle.engine_number if 'engine_number' in vehicle._fields else '',
            'license_plate': vehicle.license_plate or '',
            'model_name': vehicle.model_id.display_name if vehicle.model_id else '',
            'color': vehicle.color or '',
            'odometer': f'{vehicle.odometer:,.0f} km' if vehicle.odometer else '0 km',
            'role': self._sel_label(vehicle, 'vehicle_role') if 'vehicle_role' in vehicle._fields else '',
            'stage': vehicle.state_id.name if vehicle.state_id else '',
            'owner_name': customer.name if customer else '',
            'owner_phone': customer.phone if customer else '',
            'owner_email': customer.email if customer else '',
            'registration_date': self._fmt_date(vehicle.rto_registration_date) if 'rto_registration_date' in vehicle._fields and vehicle.rto_registration_date else self._fmt_date(vehicle.acquisition_date),
        }
        return {
            'vehicle': vehicle_info,
            'branches': tree.get('branches', []),
        }

    @api.model
    def action_print_lifecycle_report(self, vehicle_ids):
        """Return the QWeb PDF report action for the selected vehicle(s)."""
        self._check_hierarchy_access()
        vehicles = self.env['fleet.vehicle'].browse(vehicle_ids).exists()
        return self.env.ref('automobile_service.action_report_vehicle_lifecycle').report_action(vehicles)
