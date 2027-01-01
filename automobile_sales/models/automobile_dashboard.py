# -*- coding: utf-8 -*-

from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models, _
from odoo.tools import formatLang


class AutomobileDashboard(models.AbstractModel):
    """Backend data service for the Dealership Overview OWL dashboard (respects ACLs, no sudo)."""

    _name = 'automobile.dashboard'
    _description = 'Automobile Dealership Dashboard'

    @api.model
    def _get_role_profile(self):
        """Resolve strict role- and group-based dashboard visibility from security groups."""
        user = self.env.user
        has_group = user.has_group
        is_admin = (
            has_group('automobile_sales.group_automobile_admin')
            or has_group('base.group_system')
        )
        is_sales_manager = has_group('automobile_sales.group_automobile_sales_manager')
        is_manager = bool(is_admin or is_sales_manager)
        is_salesperson = has_group('automobile_sales.group_automobile_salesperson')
        is_trade_emp = has_group('automobile_sales.group_trade_employee')
        is_trade_insp = has_group('automobile_sales.group_trade_in_inspector')
        is_quality_team = has_group('automobile_sales.group_quality_team')
        is_quality_insp = has_group('automobile_sales.group_quality_inspector')
        is_rto = has_group('automobile_sales.group_rto_registration')
        is_service_emp = has_group('automobile_sales.group_service_employee')
        is_service_mgr = has_group('automobile_sales.group_service_manager')
        is_fleet = (
            has_group('automobile_sales.group_automobile_inventory_manager')
            or has_group('fleet.fleet_group_manager')
        )

        can_crm_sales = bool(is_manager or is_salesperson)
        can_insurance = bool(is_manager or is_salesperson)
        can_rto = bool(is_manager or is_rto)
        can_stock = bool(is_manager or is_fleet)
        can_quality = bool(is_admin or is_quality_team or is_quality_insp)
        can_quality_insp = bool(is_admin or is_quality_insp)
        can_trade_in = bool(is_admin or is_trade_emp or is_trade_insp)
        can_trade_insp = bool(is_admin or is_trade_insp)
        can_service = bool(is_admin or is_service_mgr or is_service_emp)
        can_service_mgr = bool(is_admin or is_service_mgr)
        service_only = bool(
            can_service and not (can_crm_sales or can_rto or can_stock or can_quality or can_trade_in)
        )
        service_emp_restricted = bool(is_service_emp and not can_service_mgr)

        return {
            'is_admin': is_admin,
            'is_sales_manager': is_sales_manager,
            'is_manager': is_manager,
            'is_service_manager': is_service_mgr,
            'is_service_employee': is_service_emp,
            'salesperson_restricted': bool(is_salesperson and not is_manager),
            'can_crm_sales': can_crm_sales,
            'can_deliveries': bool(is_manager or is_salesperson or is_fleet),
            'can_insurance': can_insurance,
            'can_rto': can_rto,
            'can_stock': can_stock,
            'can_fleet': bool(is_admin or is_fleet),
            'can_quality': can_quality,
            'can_quality_insp': can_quality_insp,
            'can_trade_in': can_trade_in,
            'can_trade_insp': can_trade_insp,
            'can_service': can_service,
            'can_service_manager': can_service_mgr,
            'service_only': service_only,
            'service_emp_restricted': service_emp_restricted,
            'readiness_columns': {
                'show_salesperson': is_manager,
                'show_pdi': is_admin,
                'show_insurance': can_insurance,
                'show_rto': is_manager,
                'show_delivery': can_crm_sales,
                'show_payment': can_crm_sales,
            },
        }

    @api.model
    def _has_read(self, model_name):
        """Return True if current user has read access to model_name without sudo."""
        return bool(model_name in self.env and self.env[model_name].has_access('read'))

    @api.model
    def _has_cru(self, model_name):
        """Return True if current user has read + create or write access on model_name."""
        if model_name not in self.env:
            return False
        model = self.env[model_name]
        return bool(model.has_access('read') and (model.has_access('write') or model.has_access('create')))

    @api.model
    def _user_tz(self):
        tz_name = self.env.user.tz or self.env.company.partner_id.tz or 'UTC'
        try:
            return pytz.timezone(tz_name)
        except pytz.UnknownTimeZoneError:
            return pytz.UTC

    @api.model
    def _local_dates_to_utc_range(self, date_start, date_end):
        """Convert inclusive local date bounds to naive UTC datetime strings."""
        tz = self._user_tz()
        dt_start = tz.localize(datetime.combine(date_start, time.min)).astimezone(pytz.UTC).replace(tzinfo=None)
        dt_end = tz.localize(datetime.combine(date_end, time.max)).astimezone(pytz.UTC).replace(tzinfo=None)
        return fields.Datetime.to_string(dt_start), fields.Datetime.to_string(dt_end)

    @api.model
    def _get_period_bounds(self, period):
        """Compute current and previous period UTC datetime strings."""
        today = fields.Date.context_today(self)
        if period == 'last_month':
            this_first = today.replace(day=1)
            cur_end = this_first - timedelta(days=1)
            cur_start = cur_end.replace(day=1)
            prev_end = cur_start - timedelta(days=1)
            prev_start = prev_end.replace(day=1)
        elif period == 'this_quarter':
            q_month = ((today.month - 1) // 3) * 3 + 1
            cur_start = today.replace(month=q_month, day=1)
            cur_end = today
            prev_end = cur_start - timedelta(days=1)
            prev_q_month = ((prev_end.month - 1) // 3) * 3 + 1
            prev_start = prev_end.replace(month=prev_q_month, day=1)
        elif period == 'this_year':
            cur_start = today.replace(month=1, day=1)
            cur_end = today
            prev_start = cur_start.replace(year=cur_start.year - 1)
            prev_end = cur_end.replace(year=cur_end.year - 1)
        elif period == 'all':
            return None, None, None, None
        else:  # 'this_month' default
            cur_start = today.replace(day=1)
            cur_end = today
            prev_end = cur_start - timedelta(days=1)
            prev_start = prev_end.replace(day=1)

        s_utc, e_utc = self._local_dates_to_utc_range(cur_start, cur_end)
        ps_utc, pe_utc = self._local_dates_to_utc_range(prev_start, prev_end)
        return s_utc, e_utc, ps_utc, pe_utc

    @api.model
    def _trailing_month_buckets(self, months=6):
        """Return trailing N calendar month bounds in UTC."""
        today = fields.Date.context_today(self)
        first = today.replace(day=1)
        buckets = []
        y, m = first.year, first.month
        for offset in range(months - 1, -1, -1):
            tot_m = (y * 12 + (m - 1)) - offset
            by, bm = divmod(tot_m, 12)
            bm += 1
            b_start = first.replace(year=by, month=bm, day=1)
            if bm == 12:
                b_end = b_start.replace(year=by + 1, month=1, day=1) - timedelta(days=1)
            else:
                b_end = b_start.replace(month=bm + 1, day=1) - timedelta(days=1)
            s_utc, e_utc = self._local_dates_to_utc_range(b_start, b_end)
            buckets.append({
                'key': b_start.strftime('%Y-%m'),
                'label': b_start.strftime('%b'),
                'start_utc': s_utc,
                'end_utc': e_utc,
            })
        return buckets

    @api.model
    def _pct_delta(self, current, previous):
        """Return signed percentage change info vs previous period."""
        if not previous:
            if not current:
                return {'direction': 'flat', 'text': _('No change vs last period')}
            return {'direction': 'up', 'text': _('New vs 0 last period')}
        diff_pct = round(((current - previous) / previous) * 100)
        if diff_pct > 0:
            return {'direction': 'up', 'text': _('+%s%% vs last period', diff_pct)}
        if diff_pct < 0:
            return {'direction': 'down', 'text': _('%s%% vs last period', diff_pct)}
        return {'direction': 'flat', 'text': _('0% vs last period')}

    @api.model
    def _date_domain(self, field_name, start_utc, end_utc):
        domain = []
        if start_utc:
            domain.append((field_name, '>=', start_utc))
        if end_utc:
            domain.append((field_name, '<=', end_utc))
        return domain

    @api.model
    def _category_domain(self, model_name, category_id):
        if not category_id:
            return []
        if model_name in ('crm.lead', 'sale.order', 'automobile.job.card'):
            return ['|', ('fleet_model_id.category_id', '=', category_id), ('parent_fleet_model_id.category_id', '=', category_id)]
        if model_name == 'automobile.test.drive':
            return [('fleet_vehicle_id.category_id', '=', category_id)]
        if model_name == 'stock.picking':
            return ['|', ('sale_id.fleet_model_id.category_id', '=', category_id), ('sale_id.parent_fleet_model_id.category_id', '=', category_id)]
        if model_name == 'fleet.vehicle':
            return [('category_id', '=', category_id)]
        if model_name in ('automobile.pdi', 'automobile.rto.registration'):
            return [('fleet_model_id.category_id', '=', category_id)]
        if model_name == 'automobile.insurance.policy':
            return ['|', ('sale_order_id.fleet_model_id.category_id', '=', category_id), ('sale_order_id.parent_fleet_model_id.category_id', '=', category_id)]
        return []

    @api.model
    def _vehicle_domain(self, model_name, vehicle_model_id, vehicle_variant_id):
        """Return Fleet Model / Vehicle Variant filter domain for a given model."""
        if vehicle_variant_id:
            if model_name in ('crm.lead', 'sale.order', 'automobile.job.card', 'automobile.pdi', 'automobile.rto.registration'):
                return [('fleet_model_id', '=', vehicle_variant_id)]
            if model_name in ('automobile.test.drive', 'fleet.vehicle'):
                col = 'fleet_vehicle_id.model_id' if model_name == 'automobile.test.drive' else 'model_id'
                return [(col, '=', vehicle_variant_id)]
            if model_name == 'stock.picking':
                return [('sale_id.fleet_model_id', '=', vehicle_variant_id)]
            if model_name == 'automobile.insurance.policy':
                return [('sale_order_id.fleet_model_id', '=', vehicle_variant_id)]
            return []

        if not vehicle_model_id:
            return []
        if model_name in ('crm.lead', 'sale.order', 'automobile.job.card'):
            return ['|', ('parent_fleet_model_id', '=', vehicle_model_id), '|', ('fleet_model_id.parent_model', '=', vehicle_model_id), ('fleet_model_id', '=', vehicle_model_id)]
        if model_name == 'automobile.test.drive':
            return ['|', ('fleet_vehicle_id.parent_model_id', '=', vehicle_model_id), '|', ('fleet_vehicle_id.model_id.parent_model', '=', vehicle_model_id), ('fleet_vehicle_id.model_id', '=', vehicle_model_id)]
        if model_name == 'fleet.vehicle':
            return ['|', ('parent_model_id', '=', vehicle_model_id), '|', ('model_id.parent_model', '=', vehicle_model_id), ('model_id', '=', vehicle_model_id)]
        if model_name == 'stock.picking':
            return ['|', ('sale_id.parent_fleet_model_id', '=', vehicle_model_id), '|', ('sale_id.fleet_model_id.parent_model', '=', vehicle_model_id), ('sale_id.fleet_model_id', '=', vehicle_model_id)]
        if model_name in ('automobile.pdi', 'automobile.rto.registration'):
            return ['|', ('fleet_model_id.parent_model', '=', vehicle_model_id), ('fleet_model_id', '=', vehicle_model_id)]
        if model_name == 'automobile.insurance.policy':
            return ['|', ('sale_order_id.parent_fleet_model_id', '=', vehicle_model_id), '|', ('sale_order_id.fleet_model_id.parent_model', '=', vehicle_model_id), ('sale_order_id.fleet_model_id', '=', vehicle_model_id)]
        return []

    @api.model
    def _salesperson_domain(self, model_name, salesperson_id):
        if not salesperson_id:
            return []
        if model_name in ('crm.lead', 'sale.order', 'automobile.job.card'):
            return [('user_id', '=', salesperson_id)]
        if model_name == 'automobile.test.drive':
            return ['|', ('employee_id', '=', salesperson_id), ('lead_id.user_id', '=', salesperson_id)]
        if model_name == 'stock.picking':
            return [('sale_id.user_id', '=', salesperson_id)]
        if model_name == 'automobile.insurance.policy':
            return ['|', ('sale_order_id.user_id', '=', salesperson_id), ('create_uid', '=', salesperson_id)]
        if model_name in ('automobile.pdi', 'automobile.rto.registration'):
            return [('sale_order_id.user_id', '=', salesperson_id)]
        return []

    @api.model
    def _common_domain(self, model_name, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id):
        return (
            self._salesperson_domain(model_name, salesperson_id)
            + self._category_domain(model_name, category_id)
            + self._vehicle_domain(model_name, vehicle_model_id, vehicle_variant_id)
        )

    @api.model
    def _get_filter_options(self, role, category_id=False, vehicle_model_id=False):
        """Return header dropdown options based on role permissions."""
        salespersons = []
        if role['is_manager'] and self._has_read('res.users'):
            sp_group = self.env.ref('automobile_sales.group_automobile_salesperson', raise_if_not_found=False)
            domain = [('share', '=', False)]
            if sp_group:
                domain.append(('all_group_ids', 'in', [sp_group.id]))
            salespersons = [
                {'id': u.id, 'name': u.name}
                for u in self.env['res.users'].search(domain, order='name')
            ]

        categories = []
        if (role['can_crm_sales'] or role['can_stock']) and self._has_read('fleet.vehicle.model.category'):
            categories = [
                {'id': c.id, 'name': c.name}
                for c in self.env['fleet.vehicle.model.category'].search([], order='sequence, name')
            ]

        fleet_models = []
        vehicle_variants = []
        if role['is_manager'] and self._has_read('fleet.vehicle.model'):
            model_dom = [('parent_model', '=', False)]
            if category_id:
                model_dom.append(('category_id', '=', category_id))
            fleet_models = [
                {'id': m.id, 'name': m.display_name or m.name}
                for m in self.env['fleet.vehicle.model'].search(model_dom, order='name')
            ]
            if vehicle_model_id:
                vehicle_variants = [
                    {'id': v.id, 'name': v.display_name or v.name}
                    for v in self.env['fleet.vehicle.model'].search(
                        [('parent_model', '=', vehicle_model_id)],
                        order='name',
                    )
                ]

        service_employees = []
        if role['can_service_manager'] and role['service_only'] and self._has_read('res.users'):
            emp_domain = self.env['repair.order']._get_service_employee_domain()
            service_employees = [
                {'id': u.id, 'name': u.name}
                for u in self.env['res.users'].search(emp_domain, order='name')
            ]

        return {
            'salespersons': salespersons,
            'categories': categories,
            'fleet_models': fleet_models,
            'vehicle_variants': vehicle_variants,
            'service_employees': service_employees,
        }

    @api.model
    def _service_repair_domain(self, role, service_employee_id=False, service_job_type=''):
        """Return base repair.order domain scoped to Service Employee / Manager filters."""
        domain = []
        if role['service_emp_restricted']:
            domain.append(('user_id', '=', self.env.user.id))
        elif service_employee_id:
            if str(service_employee_id) == 'unassigned':
                domain.append(('user_id', '=', False))
            else:
                domain.append(('user_id', '=', int(service_employee_id)))

        if service_job_type == 'customisation':
            domain.append(('is_automobile_customisation', '=', True))
        elif service_job_type == 'pdi':
            domain.append(('automobile_pdi_id', '!=', False))
        elif service_job_type == 'hsrp':
            domain.append(('automobile_license_plate_id', '!=', False))
        elif service_job_type == 'general':
            domain += [
                ('is_automobile_customisation', '=', False),
                ('automobile_pdi_id', '=', False),
                ('automobile_license_plate_id', '=', False),
            ]
        return domain

    @api.model
    def _build_action_queue(
        self, role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id,
        service_employee_id=False, service_job_type='',
    ):
        """Build role-scoped operational action queue (current backlog, ignores period filter)."""
        queue = []
        now_dt = fields.Datetime.now()
        today = fields.Date.context_today(self)
        expiring_cutoff = today + timedelta(days=7)

        if role['is_manager'] and self._has_cru('sale.order'):
            dom = [('is_automobile_order', '=', True), ('manager_approval_state', '=', 'pending'), ('state', '!=', 'cancel')]
            dom += self._common_domain('sale.order', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
            cnt = self.env['sale.order'].search_count(dom)
            queue.append({
                'waiting_on': _('Sales Manager'),
                'item': _('Quotation approvals'),
                'count': cnt,
                'severity': 'warning' if cnt else 'neutral',
                'action': {'name': _('Quotations Pending Approval'), 'res_model': 'sale.order', 'domain': dom},
            })

        if role['is_manager'] and self._has_cru('automobile.rto.registration'):
            dom = [('road_tax_payment_state', '=', 'requested'), ('state', '!=', 'cancelled')]
            dom += self._common_domain('automobile.rto.registration', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
            cnt = self.env['automobile.rto.registration'].search_count(dom)
            queue.append({
                'waiting_on': _('Sales Manager'),
                'item': _('Road tax payment approvals'),
                'count': cnt,
                'severity': 'warning' if cnt else 'neutral',
                'action': {'name': _('Road Tax Approvals'), 'res_model': 'automobile.rto.registration', 'domain': dom},
            })

        if role['can_crm_sales'] and self._has_cru('sale.order'):
            base_dom = [('is_automobile_order', '=', True), ('state', '=', 'sale')]
            base_dom += self._common_domain('sale.order', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
            base_orders = self.env['sale.order'].search(base_dom)
            unpaid_ids = base_orders.filtered(
                lambda o: o.is_operational_clearance_done and not o.is_customer_invoice_paid
            ).ids
            queue.append({
                'waiting_on': _('Salesperson') if role['salesperson_restricted'] else _('Sales Manager'),
                'item': _('Orders awaiting customer payment'),
                'count': len(unpaid_ids),
                'severity': 'warning' if unpaid_ids else 'neutral',
                'action': {'name': _('Orders Awaiting Payment'), 'res_model': 'sale.order', 'domain': [('id', 'in', unpaid_ids)]},
            })

        if role['can_insurance'] and self._has_cru('automobile.insurance.policy'):
            dom = [('state', 'in', ('requested', 'accepted'))]
            dom += self._common_domain('automobile.insurance.policy', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
            cnt = self.env['automobile.insurance.policy'].search_count(dom)
            queue.append({
                'waiting_on': _('Salesperson') if role['salesperson_restricted'] else _('Insurance Desk'),
                'item': _('Requested insurance policies'),
                'count': cnt,
                'severity': 'warning' if cnt else 'neutral',
                'action': {'name': _('Requested Insurance Policies'), 'res_model': 'automobile.insurance.policy', 'domain': dom},
            })

        if role['can_trade_in'] and self._has_cru('automobile.trade.in'):
            if role['can_trade_insp']:
                dom = [('state', '=', 'submitted')]
                cnt = self.env['automobile.trade.in'].search_count(dom)
                queue.append({
                    'waiting_on': _('Trade-In Inspector'),
                    'item': _('Trade-ins to review'),
                    'count': cnt,
                    'severity': 'warning' if cnt else 'neutral',
                    'action': {'name': _('Submitted Trade-Ins'), 'res_model': 'automobile.trade.in', 'domain': dom},
                })
            else:
                dom = [('state', '=', 'pending_inspection')]
                cnt = self.env['automobile.trade.in'].search_count(dom)
                queue.append({
                    'waiting_on': _('Trade Employee'),
                    'item': _('Trade-ins pending inspection'),
                    'count': cnt,
                    'severity': 'warning' if cnt else 'neutral',
                    'action': {'name': _('Pending Trade-In Inspections'), 'res_model': 'automobile.trade.in', 'domain': dom},
                })

        if role['can_quality_insp'] and self._has_cru('automobile.pdi'):
            dom = [('state', '=', 'submitted')]
            cnt = self.env['automobile.pdi'].search_count(dom)
            queue.append({
                'waiting_on': _('Quality Inspector'),
                'item': _('PDIs to pass or fail'),
                'count': cnt,
                'severity': 'warning' if cnt else 'neutral',
                'action': {'name': _('Submitted PDIs'), 'res_model': 'automobile.pdi', 'domain': dom},
            })
        elif role['can_quality'] and self._has_cru('automobile.pdi'):
            dom = [('state', 'in', ('assigned', 'in_progress'))]
            cnt = self.env['automobile.pdi'].search_count(dom)
            queue.append({
                'waiting_on': _('Quality Team'),
                'item': _('Assigned PDIs to inspect'),
                'count': cnt,
                'severity': 'warning' if cnt else 'neutral',
                'action': {'name': _('Assigned PDIs'), 'res_model': 'automobile.pdi', 'domain': dom},
            })

        if role['can_quality'] and self._has_cru('automobile.pdi'):
            dom = [('inspection_deadline', '!=', False), ('inspection_deadline', '<', fields.Datetime.to_string(now_dt)), ('state', 'not in', ('passed', 'failed'))]
            cnt = self.env['automobile.pdi'].search_count(dom)
            queue.append({
                'waiting_on': _('Quality Team'),
                'item': _('Overdue PDI inspections'),
                'count': cnt,
                'severity': 'danger' if cnt else 'neutral',
                'action': {'name': _('Overdue PDIs'), 'res_model': 'automobile.pdi', 'domain': dom},
            })

        if role['can_rto'] and self._has_cru('automobile.license.plate'):
            dom = [('state', '=', 'not_ordered'), ('rto_state', '!=', 'cancelled')]
            cnt = self.env['automobile.license.plate'].search_count(dom)
            queue.append({
                'waiting_on': _('RTO Team'),
                'item': _('HSRP plates not ordered'),
                'count': cnt,
                'severity': 'danger' if cnt else 'neutral',
                'action': {'name': _('HSRP Plates Not Ordered'), 'res_model': 'automobile.license.plate', 'domain': dom},
            })

        if role['can_rto'] and self._has_cru('automobile.fancy.number'):
            dom = [
                ('state', 'in', ('requested', 'auction_pending', 'allotted')),
                ('rto_state', '!=', 'cancelled'),
                ('fancy_allotment_expiry', '!=', False),
                ('fancy_allotment_expiry', '<=', expiring_cutoff),
            ]
            cnt = self.env['automobile.fancy.number'].search_count(dom)
            queue.append({
                'waiting_on': _('RTO Team'),
                'item': _('Fancy numbers expiring'),
                'count': cnt,
                'severity': 'danger' if cnt else 'neutral',
                'action': {'name': _('Expiring Fancy Numbers'), 'res_model': 'automobile.fancy.number', 'domain': dom},
            })

        if role['can_rto'] and not role['is_manager'] and self._has_cru('automobile.rto.registration'):
            dom = [('state', '=', 'registered'), ('rc_state', '=', 'pending')]
            cnt = self.env['automobile.rto.registration'].search_count(dom)
            queue.append({
                'waiting_on': _('RTO Team'),
                'item': _('RC books pending issue'),
                'count': cnt,
                'severity': 'warning' if cnt else 'neutral',
                'action': {'name': _('Pending Digital RC'), 'res_model': 'automobile.rto.registration', 'domain': dom},
            })

        if role['can_fleet'] and not role['can_crm_sales'] and self._has_read('stock.picking'):
            dom = [('is_automobile_delivery', '=', True), ('state', 'not in', ('done', 'cancel'))]
            cnt = self.env['stock.picking'].search_count(dom)
            queue.append({
                'waiting_on': _('Fleet Team'),
                'item': _('Deliveries pending validation'),
                'count': cnt,
                'severity': 'warning' if cnt else 'neutral',
                'action': {'name': _('Pending Vehicle Deliveries'), 'res_model': 'stock.picking', 'domain': dom},
            })

        if role['can_crm_sales'] and self._has_cru('automobile.test.drive'):
            dom = [('km_limit_exceeded', '=', True), ('state', '!=', 'cancelled')]
            dom += self._common_domain('automobile.test.drive', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
            cnt = self.env['automobile.test.drive'].search_count(dom)
            if cnt:
                queue.append({
                    'waiting_on': _('Sales Team'),
                    'item': _('Test drives exceeding KM limit'),
                    'count': cnt,
                    'severity': 'warning',
                    'action': {'name': _('KM Limit Exceeded Test Drives'), 'res_model': 'automobile.test.drive', 'domain': dom},
                })

        if role['can_service'] and self._has_read('repair.order'):
            RO = self.env['repair.order']
            svc_base = self._service_repair_domain(role, service_employee_id, service_job_type)
            now_str = fields.Datetime.to_string(now_dt)

            if role['can_service_manager']:
                unassigned_dom = svc_base + [('user_id', '=', False), ('state', 'in', ('draft', 'confirmed'))]
                cnt = RO.search_count(unassigned_dom)
                queue.append({
                    'waiting_on': _('Service Manager'),
                    'item': _('Unassigned repair orders'),
                    'count': cnt,
                    'severity': 'danger' if cnt else 'neutral',
                    'action': {'name': _('Unassigned Repair Orders'), 'res_model': 'repair.order', 'domain': unassigned_dom},
                })

                unnotified_dom = svc_base + [
                    ('user_id', '!=', False),
                    ('employee_notified', '=', False),
                    ('state', 'in', ('draft', 'confirmed')),
                ]
                cnt_unnotified = RO.search_count(unnotified_dom)
                if role['service_only'] or cnt_unnotified:
                    queue.append({
                        'waiting_on': _('Service Manager'),
                        'item': _('Assigned repairs pending notification'),
                        'count': cnt_unnotified,
                        'severity': 'warning' if cnt_unnotified else 'neutral',
                        'action': {'name': _('Repairs Pending Notification'), 'res_model': 'repair.order', 'domain': unnotified_dom},
                    })

                overdue_dom = svc_base + [('state', 'in', ('draft', 'confirmed')), ('schedule_date', '<', now_str)]
                cnt_overdue = RO.search_count(overdue_dom)
                queue.append({
                    'waiting_on': _('Service Team'),
                    'item': _('Overdue repair orders'),
                    'count': cnt_overdue,
                    'severity': 'danger' if cnt_overdue else 'neutral',
                    'action': {'name': _('Overdue Repair Orders'), 'res_model': 'repair.order', 'domain': overdue_dom},
                })

                if role['service_only']:
                    parts_dom = svc_base + [
                        ('state', 'in', ('draft', 'confirmed')),
                        ('is_parts_available', '=', False),
                        ('move_ids', '!=', False),
                    ]
                    cnt_parts = RO.search_count(parts_dom)
                    queue.append({
                        'waiting_on': _('Service Team'),
                        'item': _('Repairs waiting for parts'),
                        'count': cnt_parts,
                        'severity': 'warning' if cnt_parts else 'neutral',
                        'action': {'name': _('Repairs Waiting for Parts'), 'res_model': 'repair.order', 'domain': parts_dom},
                    })

                    cust_dom = svc_base + [('is_automobile_customisation', '=', True), ('state', 'in', ('draft', 'confirmed'))]
                    cnt_cust = RO.search_count(cust_dom)
                    queue.append({
                        'waiting_on': _('Service Team'),
                        'item': _('Open vehicle customisations'),
                        'count': cnt_cust,
                        'severity': 'warning' if cnt_cust else 'neutral',
                        'action': {'name': _('Open Vehicle Customisations'), 'res_model': 'repair.order', 'domain': cust_dom},
                    })

                    hsrp_dom = svc_base + [('automobile_license_plate_id', '!=', False), ('state', 'in', ('draft', 'confirmed'))]
                    cnt_hsrp = RO.search_count(hsrp_dom)
                    queue.append({
                        'waiting_on': _('Service Team'),
                        'item': _('Pending HSRP plate fitments'),
                        'count': cnt_hsrp,
                        'severity': 'warning' if cnt_hsrp else 'neutral',
                        'action': {'name': _('Pending HSRP Fitments'), 'res_model': 'repair.order', 'domain': hsrp_dom},
                    })
            else:
                draft_dom = svc_base + [('state', '=', 'draft')]
                cnt_draft = RO.search_count(draft_dom)
                queue.append({
                    'waiting_on': _('Assigned to Me'),
                    'item': _('New repairs to start'),
                    'count': cnt_draft,
                    'severity': 'warning' if cnt_draft else 'neutral',
                    'action': {'name': _('My New Repairs'), 'res_model': 'repair.order', 'domain': draft_dom},
                })

                conf_dom = svc_base + [('state', '=', 'confirmed')]
                cnt_conf = RO.search_count(conf_dom)
                queue.append({
                    'waiting_on': _('Assigned to Me'),
                    'item': _('Confirmed repairs to complete'),
                    'count': cnt_conf,
                    'severity': 'warning' if cnt_conf else 'neutral',
                    'action': {'name': _('My In-Progress Repairs'), 'res_model': 'repair.order', 'domain': conf_dom},
                })

                overdue_dom = svc_base + [('state', 'in', ('draft', 'confirmed')), ('schedule_date', '<', now_str)]
                cnt_overdue = RO.search_count(overdue_dom)
                queue.append({
                    'waiting_on': _('Assigned to Me'),
                    'item': _('Overdue repair orders'),
                    'count': cnt_overdue,
                    'severity': 'danger' if cnt_overdue else 'neutral',
                    'action': {'name': _('My Overdue Repairs'), 'res_model': 'repair.order', 'domain': overdue_dom},
                })

                urgent_dom = svc_base + [('state', 'in', ('draft', 'confirmed')), ('priority', '=', '1')]
                cnt_urgent = RO.search_count(urgent_dom)
                queue.append({
                    'waiting_on': _('Assigned to Me'),
                    'item': _('Urgent priority jobs'),
                    'count': cnt_urgent,
                    'severity': 'danger' if cnt_urgent else 'neutral',
                    'action': {'name': _('My Urgent Repairs'), 'res_model': 'repair.order', 'domain': urgent_dom},
                })

                parts_dom = svc_base + [
                    ('state', 'in', ('draft', 'confirmed')),
                    ('is_parts_available', '=', False),
                    ('move_ids', '!=', False),
                ]
                cnt_parts = RO.search_count(parts_dom)
                queue.append({
                    'waiting_on': _('Parts'),
                    'item': _('Waiting for spare parts'),
                    'count': cnt_parts,
                    'severity': 'warning' if cnt_parts else 'neutral',
                    'action': {'name': _('My Repairs Waiting for Parts'), 'res_model': 'repair.order', 'domain': parts_dom},
                })

        return queue

    @api.model
    def _build_kpis(
        self, role, start_utc, end_utc, prev_s_utc, prev_e_utc,
        salesperson_id, category_id, vehicle_model_id, vehicle_variant_id, action_queue,
        service_employee_id=False, service_job_type='',
    ):
        """Build visible top KPI cards with comparison deltas and click-through actions."""
        kpis = []
        enquiry_count = 0

        if role['can_crm_sales'] and self._has_read('crm.lead'):
            Lead = self.env['crm.lead']
            base_dom = [('active', '=', True)] + self._common_domain('crm.lead', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
            cur_dom = base_dom + self._date_domain('create_date', start_utc, end_utc)
            enquiry_count = Lead.search_count(cur_dom)
            prev_cnt = Lead.search_count(base_dom + self._date_domain('create_date', prev_s_utc, prev_e_utc)) if (prev_s_utc and prev_e_utc) else 0
            delta = self._pct_delta(enquiry_count, prev_cnt) if (prev_s_utc and prev_e_utc) else {'direction': 'flat', 'text': _('All time')}
            kpis.append({
                'key': 'enquiries',
                'label': _('New enquiries'),
                'value': str(enquiry_count),
                'sub_text': delta['text'],
                'sub_direction': delta['direction'],
                'color': 'primary',
                'action': {'name': _('Enquiries'), 'res_model': 'crm.lead', 'domain': cur_dom},
            })

        if role['can_crm_sales'] and self._has_read('automobile.test.drive'):
            TD = self.env['automobile.test.drive']
            base_dom = [('state', 'not in', ('draft', 'cancelled'))] + self._common_domain('automobile.test.drive', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
            cur_dom = base_dom + self._date_domain('scheduled_start', start_utc, end_utc)
            td_cnt = TD.search_count(cur_dom)
            km_exc_cnt = TD.search_count(cur_dom + [('km_limit_exceeded', '=', True)])
            conv_pct = round((td_cnt / enquiry_count) * 100) if enquiry_count else 0
            sub = _('%s%% of enquiries', conv_pct)
            if km_exc_cnt:
                sub = _('%s%% of enquiries · %s KM exceeded', conv_pct, km_exc_cnt)
            kpis.append({
                'key': 'test_drives',
                'label': _('Test drives'),
                'value': str(td_cnt),
                'sub_text': sub,
                'sub_direction': 'warning' if km_exc_cnt else 'purple',
                'color': 'purple',
                'action': {'name': _('Test Drives'), 'res_model': 'automobile.test.drive', 'domain': cur_dom},
            })

        if role['can_crm_sales'] and self._has_read('sale.order'):
            SO = self.env['sale.order']
            base_dom = [('is_automobile_order', '=', True), ('state', '=', 'sale')] + self._common_domain('sale.order', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
            cur_dom = base_dom + self._date_domain('date_order', start_utc, end_utc)
            so_cnt = SO.search_count(cur_dom)
            prev_so = SO.search_count(base_dom + self._date_domain('date_order', prev_s_utc, prev_e_utc)) if (prev_s_utc and prev_e_utc) else 0
            delta = self._pct_delta(so_cnt, prev_so) if (prev_s_utc and prev_e_utc) else {'direction': 'flat', 'text': _('All time')}
            kpis.append({
                'key': 'sales_orders',
                'label': _('Sales orders'),
                'value': str(so_cnt),
                'sub_text': delta['text'],
                'sub_direction': delta['direction'],
                'color': 'warning',
                'action': {'name': _('Sales Orders'), 'res_model': 'sale.order', 'domain': cur_dom},
            })

            agg = SO._read_group(cur_dom, [], ['amount_untaxed:sum'])
            total_untaxed = float(agg[0][0] or 0.0) if agg else 0.0
            kpis.append({
                'key': 'order_value',
                'label': _('Order value'),
                'value': formatLang(self.env, total_untaxed, currency_obj=self.env.company.currency_id),
                'sub_text': _('Untaxed amount'),
                'sub_direction': 'up',
                'color': 'success',
                'action': {'name': _('Sales Orders'), 'res_model': 'sale.order', 'domain': cur_dom},
            })

        if role['can_deliveries'] and self._has_read('stock.picking'):
            Picking = self.env['stock.picking']
            base_dom = [('is_automobile_delivery', '=', True), ('state', '=', 'done')] + self._common_domain('stock.picking', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
            cur_dom = base_dom + self._date_domain('date_done', start_utc, end_utc)
            deliv_cnt = Picking.search_count(cur_dom)
            prev_deliv = Picking.search_count(base_dom + self._date_domain('date_done', prev_s_utc, prev_e_utc)) if (prev_s_utc and prev_e_utc) else 0
            delta = self._pct_delta(deliv_cnt, prev_deliv) if (prev_s_utc and prev_e_utc) else {'direction': 'flat', 'text': _('All time')}
            kpis.append({
                'key': 'deliveries',
                'label': _('Vehicles delivered'),
                'value': str(deliv_cnt),
                'sub_text': delta['text'],
                'sub_direction': delta['direction'],
                'color': 'danger',
                'action': {'name': _('Vehicles Delivered'), 'res_model': 'stock.picking', 'domain': cur_dom},
            })

        if role['service_only'] and self._has_read('repair.order'):
            RO = self.env['repair.order']
            svc_base = self._service_repair_domain(role, service_employee_id, service_job_type)
            now_str = fields.Datetime.to_string(fields.Datetime.now())

            cur_all_dom = svc_base + [('state', '!=', 'cancel')] + self._date_domain('create_date', start_utc, end_utc)
            all_cnt = RO.search_count(cur_all_dom)
            prev_all = RO.search_count(svc_base + [('state', '!=', 'cancel')] + self._date_domain('create_date', prev_s_utc, prev_e_utc)) if (prev_s_utc and prev_e_utc) else 0
            delta_all = self._pct_delta(all_cnt, prev_all) if (prev_s_utc and prev_e_utc) else {'direction': 'flat', 'text': _('All time')}
            kpis.append({
                'key': 'service_total',
                'label': _('My assigned repairs') if role['service_emp_restricted'] else _('Total repairs'),
                'value': str(all_cnt),
                'sub_text': delta_all['text'],
                'sub_direction': delta_all['direction'],
                'color': 'primary',
                'action': {'name': _('Repair Orders'), 'res_model': 'repair.order', 'domain': cur_all_dom},
            })

            if role['can_service_manager']:
                unassigned_dom = svc_base + [('user_id', '=', False), ('state', 'in', ('draft', 'confirmed'))]
                unassigned_cnt = RO.search_count(unassigned_dom)
                kpis.append({
                    'key': 'service_unassigned',
                    'label': _('Unassigned repairs'),
                    'value': str(unassigned_cnt),
                    'sub_text': _('Awaiting technician assignment') if unassigned_cnt else _('All open jobs assigned'),
                    'sub_direction': 'warning' if unassigned_cnt else 'up',
                    'color': 'warning',
                    'action': {'name': _('Unassigned Repair Orders'), 'res_model': 'repair.order', 'domain': unassigned_dom},
                })

                open_dom = svc_base + [('state', 'in', ('draft', 'confirmed'))]
                open_cnt = RO.search_count(open_dom)
                conf_cnt = RO.search_count(svc_base + [('state', '=', 'confirmed')])
                draft_cnt = RO.search_count(svc_base + [('state', '=', 'draft')])
                kpis.append({
                    'key': 'service_open',
                    'label': _('Open repairs'),
                    'value': str(open_cnt),
                    'sub_text': _('%s confirmed · %s new', conf_cnt, draft_cnt),
                    'sub_direction': 'purple',
                    'color': 'purple',
                    'action': {'name': _('Open Repair Orders'), 'res_model': 'repair.order', 'domain': open_dom},
                })
            else:
                draft_dom = svc_base + [('state', '=', 'draft')]
                draft_cnt = RO.search_count(draft_dom)
                kpis.append({
                    'key': 'service_draft',
                    'label': _('New (to start)'),
                    'value': str(draft_cnt),
                    'sub_text': _('Awaiting start') if draft_cnt else _('No unstarted jobs'),
                    'sub_direction': 'warning' if draft_cnt else 'up',
                    'color': 'warning',
                    'action': {'name': _('My New Repairs'), 'res_model': 'repair.order', 'domain': draft_dom},
                })

                conf_dom = svc_base + [('state', '=', 'confirmed')]
                conf_cnt = RO.search_count(conf_dom)
                kpis.append({
                    'key': 'service_confirmed',
                    'label': _('In progress'),
                    'value': str(conf_cnt),
                    'sub_text': _('Active workshop jobs'),
                    'sub_direction': 'purple',
                    'color': 'purple',
                    'action': {'name': _('My In-Progress Repairs'), 'res_model': 'repair.order', 'domain': conf_dom},
                })

            done_dom = svc_base + [('state', '=', 'done')] + self._date_domain('write_date', start_utc, end_utc)
            done_cnt = RO.search_count(done_dom)
            prev_done = RO.search_count(svc_base + [('state', '=', 'done')] + self._date_domain('write_date', prev_s_utc, prev_e_utc)) if (prev_s_utc and prev_e_utc) else 0
            delta_done = self._pct_delta(done_cnt, prev_done) if (prev_s_utc and prev_e_utc) else {'direction': 'flat', 'text': _('All time')}
            kpis.append({
                'key': 'service_done',
                'label': _('Completed by me') if role['service_emp_restricted'] else _('Completed repairs'),
                'value': str(done_cnt),
                'sub_text': delta_done['text'],
                'sub_direction': delta_done['direction'],
                'color': 'success',
                'action': {'name': _('Completed Repair Orders'), 'res_model': 'repair.order', 'domain': done_dom},
            })

            attention_dom = svc_base + [
                ('state', 'in', ('draft', 'confirmed')),
                '|', ('schedule_date', '<', now_str), ('priority', '=', '1'),
            ]
            overdue_cnt = RO.search_count(svc_base + [('state', 'in', ('draft', 'confirmed')), ('schedule_date', '<', now_str)])
            urgent_cnt = RO.search_count(svc_base + [('state', 'in', ('draft', 'confirmed')), ('priority', '=', '1')])
            attention_cnt = RO.search_count(attention_dom)
            kpis.append({
                'key': 'service_attention',
                'label': _('Overdue / Urgent'),
                'value': str(attention_cnt),
                'sub_text': _('%s overdue · %s urgent', overdue_cnt, urgent_cnt),
                'sub_direction': 'down' if attention_cnt else 'up',
                'color': 'danger',
                'action': {'name': _('Overdue or Urgent Repairs'), 'res_model': 'repair.order', 'domain': attention_dom},
            })

        if action_queue:
            pending_total = sum(item['count'] for item in action_queue)
            sales_mgr_label = _('Sales Manager')
            svc_mgr_label = _('Service Manager')
            mgr_pending = sum(item['count'] for item in action_queue if item['waiting_on'] == sales_mgr_label)
            svc_mgr_pending = sum(item['count'] for item in action_queue if item['waiting_on'] == svc_mgr_label)
            if mgr_pending:
                sub_text = _('%s need Sales Manager', mgr_pending)
            elif svc_mgr_pending:
                sub_text = _('%s need Service Manager', svc_mgr_pending)
            else:
                sub_text = _('Active workflow queue')
            first_action = next((item['action'] for item in action_queue if item['count'] > 0), action_queue[0]['action'])
            kpis.append({
                'key': 'pending_actions',
                'label': _('Pending actions'),
                'value': str(pending_total),
                'sub_text': sub_text,
                'sub_direction': 'warning' if pending_total else 'flat',
                'color': 'warning',
                'action': first_action,
            })

        return kpis

    @api.model
    def _build_trend_chart(self, role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id):
        """Build 6-month grouped bar payload comparing confirmed Orders vs completed Deliveries."""
        if not (role['can_crm_sales'] and self._has_read('sale.order') and self._has_read('stock.picking')):
            return False
        buckets = self._trailing_month_buckets(6)
        SO = self.env['sale.order']
        Picking = self.env['stock.picking']
        so_base = [('is_automobile_order', '=', True), ('state', '=', 'sale')] + self._common_domain('sale.order', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
        pk_base = [('is_automobile_delivery', '=', True), ('state', '=', 'done')] + self._common_domain('stock.picking', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)

        labels, orders, deliveries = [], [], []
        order_actions, delivery_actions = [], []
        for b in buckets:
            labels.append(b['label'])
            o_dom = so_base + [('date_order', '>=', b['start_utc']), ('date_order', '<=', b['end_utc'])]
            d_dom = pk_base + [('date_done', '>=', b['start_utc']), ('date_done', '<=', b['end_utc'])]
            orders.append(SO.search_count(o_dom))
            deliveries.append(Picking.search_count(d_dom))
            order_actions.append({'name': _('Orders (%s)', b['label']), 'res_model': 'sale.order', 'domain': o_dom})
            delivery_actions.append({'name': _('Deliveries (%s)', b['label']), 'res_model': 'stock.picking', 'domain': d_dom})

        return {
            'labels': labels,
            'datasets': [
                {'label': _('Orders'), 'data': orders, 'color': '#2563eb', 'actions': order_actions},
                {'label': _('Delivered'), 'data': deliveries, 'color': '#16a34a', 'actions': delivery_actions},
            ],
        }

    @api.model
    def _build_funnel_chart(self, role, start_utc, end_utc, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id):
        """Build Sales Funnel horizontal bar steps (counts per step in period)."""
        if not role['can_crm_sales']:
            return False
        steps = []
        if self._has_read('crm.lead'):
            dom = [('active', '=', True)] + self._common_domain('crm.lead', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id) + self._date_domain('create_date', start_utc, end_utc)
            steps.append((_('Enquiries'), self.env['crm.lead'].search_count(dom), {'name': _('Enquiries'), 'res_model': 'crm.lead', 'domain': dom}))
        if self._has_read('automobile.test.drive'):
            dom = [('state', 'not in', ('draft', 'cancelled'))] + self._common_domain('automobile.test.drive', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id) + self._date_domain('scheduled_start', start_utc, end_utc)
            steps.append((_('Test drives'), self.env['automobile.test.drive'].search_count(dom), {'name': _('Test Drives'), 'res_model': 'automobile.test.drive', 'domain': dom}))
        if self._has_read('automobile.job.card'):
            dom = [('state', '!=', 'cancelled')] + self._common_domain('automobile.job.card', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id) + self._date_domain('create_date', start_utc, end_utc)
            steps.append((_('Job cards'), self.env['automobile.job.card'].search_count(dom), {'name': _('Job Cards'), 'res_model': 'automobile.job.card', 'domain': dom}))
        if self._has_read('sale.order'):
            q_dom = [('is_automobile_order', '=', True), ('state', '!=', 'cancel')] + self._common_domain('sale.order', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id) + self._date_domain('date_order', start_utc, end_utc)
            steps.append((_('Quotations'), self.env['sale.order'].search_count(q_dom), {'name': _('Quotations'), 'res_model': 'sale.order', 'domain': q_dom}))
            o_dom = [('is_automobile_order', '=', True), ('state', '=', 'sale')] + self._common_domain('sale.order', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id) + self._date_domain('date_order', start_utc, end_utc)
            steps.append((_('Sales orders'), self.env['sale.order'].search_count(o_dom), {'name': _('Sales Orders'), 'res_model': 'sale.order', 'domain': o_dom}))
        if self._has_read('stock.picking'):
            d_dom = [('is_automobile_delivery', '=', True), ('state', '=', 'done')] + self._common_domain('stock.picking', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id) + self._date_domain('date_done', start_utc, end_utc)
            steps.append((_('Delivered'), self.env['stock.picking'].search_count(d_dom), {'name': _('Vehicles Delivered'), 'res_model': 'stock.picking', 'domain': d_dom}))

        if not steps:
            return False
        return {
            'labels': [s[0] for s in steps],
            'data': [s[1] for s in steps],
            'actions': [s[2] for s in steps],
            'color': '#2563eb',
        }

    @api.model
    def _build_quotation_stages_chart(self, role, start_utc, end_utc, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id):
        """Build Quotation Stages doughnut chart grouped by sale.order.automobile_stage."""
        if not (role['can_crm_sales'] and self._has_read('sale.order')):
            return False
        base_dom = [('is_automobile_order', '=', True), ('state', '!=', 'cancel')] + self._common_domain('sale.order', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id) + self._date_domain('date_order', start_utc, end_utc)
        rows = self.env['sale.order']._read_group(base_dom, ['automobile_stage'], ['__count'])
        counts = {stage: cnt for stage, cnt in rows if stage}
        stage_defs = [
            ('draft', _('Draft quotation'), '#64748b'),
            ('pending_approval', _('Pending approval'), '#d97706'),
            ('manager_approved', _('Manager approved'), '#7c3aed'),
            ('sent', _('Sent to customer'), '#2563eb'),
            ('customer_accepted', _('Customer accepted'), '#0891b2'),
            ('manager_rejected', _('Manager rejected'), '#dc2626'),
            ('customer_rejected', _('Customer rejected'), '#ef4444'),
            ('sale', _('Sales order'), '#16a34a'),
        ]
        core_stages = {'draft', 'pending_approval', 'manager_approved', 'sent', 'sale'}
        items = []
        for code, label, color in stage_defs:
            cnt = counts.get(code, 0)
            if code in core_stages or cnt > 0:
                items.append({
                    'label': label,
                    'count': cnt,
                    'color': color,
                    'action': {'name': label, 'res_model': 'sale.order', 'domain': base_dom + [('automobile_stage', '=', code)]},
                })
        total = sum(i['count'] for i in items)
        return {
            'items': items,
            'center_value': str(total),
            'center_label': _('quotations'),
        }

    @api.model
    def _build_pdi_chart(self, role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id):
        """Build PDI status doughnut chart strictly for Quality roles and Dealership Admin."""
        if not role['can_quality'] or not self._has_read('automobile.pdi'):
            return False
        base_dom = self._common_domain('automobile.pdi', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
        rows = self.env['automobile.pdi']._read_group(base_dom, ['state'], ['__count'])
        counts = {st: cnt for st, cnt in rows if st}
        passed = counts.get('passed', 0)
        failed = counts.get('failed', 0)
        submitted = counts.get('submitted', 0)
        in_prog = counts.get('draft', 0) + counts.get('assigned', 0) + counts.get('in_progress', 0)
        denom = passed + failed
        pass_rate = round((passed / denom) * 100) if denom else 0
        items = [
            {'label': _('Passed'), 'count': passed, 'color': '#16a34a', 'action': {'name': _('PDI Passed'), 'res_model': 'automobile.pdi', 'domain': base_dom + [('state', '=', 'passed')]}},
            {'label': _('Failed'), 'count': failed, 'color': '#dc2626', 'action': {'name': _('PDI Failed'), 'res_model': 'automobile.pdi', 'domain': base_dom + [('state', '=', 'failed')]}},
            {'label': _('Awaiting inspector'), 'count': submitted, 'color': '#d97706', 'action': {'name': _('PDI Submitted'), 'res_model': 'automobile.pdi', 'domain': base_dom + [('state', '=', 'submitted')]}},
            {'label': _('In progress'), 'count': in_prog, 'color': '#2563eb', 'action': {'name': _('PDI In Progress'), 'res_model': 'automobile.pdi', 'domain': base_dom + [('state', 'in', ('draft', 'assigned', 'in_progress'))]}},
        ]
        return {
            'items': items,
            'center_value': f'{pass_rate}%',
            'center_label': _('pass rate'),
        }

    @api.model
    def _build_rto_chart(self, role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id):
        """Build RTO registration pipeline horizontal bar chart for RTO Team, Sales Manager, and Admin."""
        if not role['can_rto'] or not self._has_read('automobile.rto.registration'):
            return False
        base_dom = [('state', '!=', 'cancelled')] + self._common_domain('automobile.rto.registration', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
        rows = self.env['automobile.rto.registration']._read_group(base_dom, ['state'], ['__count'])
        counts = {st: cnt for st, cnt in rows if st}
        stages = [
            ('draft', _('Draft'), ('draft',)),
            ('submitted', _('Submitted'), ('submitted',)),
            ('payment', _('Payment'), ('payment_requested', 'payment_initiated')),
            ('registration', _('Registration'), ('registration',)),
            ('registered', _('Registered'), ('registered',)),
            ('completed', _('Completed'), ('completed',)),
        ]
        items = []
        for _key, label, states in stages:
            cnt = sum(counts.get(s, 0) for s in states)
            items.append({
                'label': label,
                'count': cnt,
                'action': {'name': _('RTO: %s', label), 'res_model': 'automobile.rto.registration', 'domain': base_dom + [('state', 'in', list(states))]},
            })
        return {
            'labels': [i['label'] for i in items],
            'data': [i['count'] for i in items],
            'actions': [i['action'] for i in items],
            'color': '#7c3aed',
        }

    @api.model
    def _build_stock_chart(self, role, category_id, vehicle_model_id, vehicle_variant_id):
        """Build Vehicle stock by category + Demo fleet horizontal bar chart for Fleet, Sales Manager, and Admin."""
        if not role['can_stock'] or not self._has_read('fleet.vehicle'):
            return False
        FV = self.env['fleet.vehicle']
        veh_filter = self._category_domain('fleet.vehicle', category_id) + self._vehicle_domain('fleet.vehicle', vehicle_model_id, vehicle_variant_id)
        cat_dom = [('vehicle_role', '=', 'showroom_stock')] + veh_filter
        rows = FV._read_group(cat_dom, ['category_id'], ['__count'])
        labels, data, actions = [], [], []
        for cat, cnt in sorted(rows, key=lambda r: (r[0].sequence if r[0] else 9999, r[0].name if r[0] else '')):
            label = cat.name if cat else _('Uncategorized')
            dom = cat_dom + [('category_id', '=', cat.id if cat else False)]
            labels.append(label)
            data.append(cnt)
            actions.append({'name': _('Stock: %s', label), 'res_model': 'fleet.vehicle', 'domain': dom})

        demo_dom = [('vehicle_role', '=', 'demo_test_drive')] + veh_filter
        demo_cnt = FV.search_count(demo_dom)
        if demo_cnt or (not category_id and not vehicle_model_id and not vehicle_variant_id):
            labels.append(_('Demo fleet'))
            data.append(demo_cnt)
            actions.append({'name': _('Demo Fleet Vehicles'), 'res_model': 'fleet.vehicle', 'domain': demo_dom})

        return {
            'labels': labels,
            'data': data,
            'actions': actions,
            'color': '#0891b2',
        }

    @api.model
    def _build_salesperson_chart(self, role, start_utc, end_utc, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id):
        """Build Confirmed Sales Orders by Salesperson horizontal bar chart (Managers and Admin only)."""
        if not role['is_manager'] or not self._has_read('sale.order'):
            return False
        dom = [('is_automobile_order', '=', True), ('state', '=', 'sale')] + self._common_domain('sale.order', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id) + self._date_domain('date_order', start_utc, end_utc)
        rows = self.env['sale.order']._read_group(dom, ['user_id'], ['__count'])
        sorted_rows = sorted(rows, key=lambda r: r[1], reverse=True)[:8]
        labels, data, actions = [], [], []
        for user_rec, cnt in sorted_rows:
            label = user_rec.name if user_rec else _('Unassigned')
            u_dom = dom + [('user_id', '=', user_rec.id if user_rec else False)]
            labels.append(label)
            data.append(cnt)
            actions.append({'name': _('Orders: %s', label), 'res_model': 'sale.order', 'domain': u_dom})
        return {
            'labels': labels,
            'data': data,
            'actions': actions,
            'color': '#16a34a',
        }

    @api.model
    def _build_trade_in_chart(self, role):
        """Build Trade-In breakdown by state strictly for Trade Employee, Trade Inspector, and Admin."""
        if not role['can_trade_in'] or not self._has_read('automobile.trade.in'):
            return False
        rows = self.env['automobile.trade.in']._read_group([], ['state'], ['__count'])
        counts = {st: cnt for st, cnt in rows if st}
        state_map = dict(self.env['automobile.trade.in']._fields['state']._description_selection(self.env))
        items = []
        for code, label in state_map.items():
            cnt = counts.get(code, 0)
            if cnt > 0 or code in ('draft', 'pending_inspection', 'submitted', 'passed', 'customer_accepted'):
                items.append((label, cnt, {'name': label, 'res_model': 'automobile.trade.in', 'domain': [('state', '=', code)]}))
        return {
            'labels': [i[0] for i in items],
            'data': [i[1] for i in items],
            'actions': [i[2] for i in items],
            'color': '#d97706',
        }

    @api.model
    def _build_service_trend_chart(self, role, service_employee_id=False, service_job_type=''):
        """Build 6-month grouped bar payload comparing Created vs Completed Repair Orders."""
        if not role['service_only'] or not self._has_read('repair.order'):
            return False
        buckets = self._trailing_month_buckets(6)
        RO = self.env['repair.order']
        svc_base = self._service_repair_domain(role, service_employee_id, service_job_type)
        labels, created_vals, done_vals = [], [], []
        created_actions, done_actions = [], []
        for b in buckets:
            labels.append(b['label'])
            c_dom = svc_base + [('state', '!=', 'cancel'), ('create_date', '>=', b['start_utc']), ('create_date', '<=', b['end_utc'])]
            d_dom = svc_base + [('state', '=', 'done'), ('write_date', '>=', b['start_utc']), ('write_date', '<=', b['end_utc'])]
            created_vals.append(RO.search_count(c_dom))
            done_vals.append(RO.search_count(d_dom))
            created_actions.append({'name': _('Repairs Created (%s)', b['label']), 'res_model': 'repair.order', 'domain': c_dom})
            done_actions.append({'name': _('Repairs Completed (%s)', b['label']), 'res_model': 'repair.order', 'domain': d_dom})
        return {
            'labels': labels,
            'datasets': [
                {'label': _('Assigned') if role['service_emp_restricted'] else _('Created'), 'data': created_vals, 'color': '#2563eb', 'actions': created_actions},
                {'label': _('Completed'), 'data': done_vals, 'color': '#16a34a', 'actions': done_actions},
            ],
        }

    @api.model
    def _build_service_by_type_chart(self, role, start_utc, end_utc, service_employee_id=False, service_job_type=''):
        """Build Repair Orders breakdown by dealership job type (Customisation, Failed PDI, HSRP, General)."""
        if not role['can_service'] or not self._has_read('repair.order'):
            return False
        RO = self.env['repair.order']
        base_dom = (
            self._service_repair_domain(role, service_employee_id, service_job_type)
            + [('state', '!=', 'cancel')]
            + self._date_domain('create_date', start_utc, end_utc)
        )
        type_defs = [
            (_('Vehicle Customisation'), [('is_automobile_customisation', '=', True)]),
            (_('Failed PDI Repair'), [('automobile_pdi_id', '!=', False)]),
            (_('HSRP Plate Fitment'), [('automobile_license_plate_id', '!=', False)]),
            (_('General Service'), [
                ('is_automobile_customisation', '=', False),
                ('automobile_pdi_id', '=', False),
                ('automobile_license_plate_id', '=', False),
            ]),
        ]
        labels, data, actions = [], [], []
        for label, extra in type_defs:
            dom = base_dom + extra
            labels.append(label)
            data.append(RO.search_count(dom))
            actions.append({'name': label, 'res_model': 'repair.order', 'domain': dom})
        return {
            'labels': labels,
            'data': data,
            'actions': actions,
            'color': '#7c3aed',
        }

    @api.model
    def _build_service_status_chart(self, role, start_utc, end_utc, service_employee_id=False, service_job_type=''):
        """Build Repair Order status doughnut chart with completion rate."""
        if not role['can_service'] or not self._has_read('repair.order'):
            return False
        base_dom = (
            self._service_repair_domain(role, service_employee_id, service_job_type)
            + self._date_domain('create_date', start_utc, end_utc)
        )
        rows = self.env['repair.order']._read_group(base_dom, ['state'], ['__count'])
        counts = {st: cnt for st, cnt in rows if st}
        done_cnt = counts.get('done', 0)
        conf_cnt = counts.get('confirmed', 0)
        draft_cnt = counts.get('draft', 0)
        cancel_cnt = counts.get('cancel', 0)
        active_total = done_cnt + conf_cnt + draft_cnt
        completion_pct = round((done_cnt / active_total) * 100) if active_total else 0
        items = [
            {'label': _('Done'), 'count': done_cnt, 'color': '#16a34a', 'action': {'name': _('Completed Repairs'), 'res_model': 'repair.order', 'domain': base_dom + [('state', '=', 'done')]}},
            {'label': _('Confirmed'), 'count': conf_cnt, 'color': '#2563eb', 'action': {'name': _('Confirmed Repairs'), 'res_model': 'repair.order', 'domain': base_dom + [('state', '=', 'confirmed')]}},
            {'label': _('New'), 'count': draft_cnt, 'color': '#d97706', 'action': {'name': _('New Repairs'), 'res_model': 'repair.order', 'domain': base_dom + [('state', '=', 'draft')]}},
        ]
        if cancel_cnt:
            items.append({'label': _('Cancelled'), 'count': cancel_cnt, 'color': '#94a3b8', 'action': {'name': _('Cancelled Repairs'), 'res_model': 'repair.order', 'domain': base_dom + [('state', '=', 'cancel')]}})
        return {
            'items': items,
            'center_value': f'{completion_pct}%',
            'center_label': _('completed'),
        }

    @api.model
    def _build_service_by_employee_chart(self, role, service_employee_id=False, service_job_type=''):
        """Build Open Workshop Workload by Assigned Service Employee (Service Manager & Admin)."""
        if not role['can_service_manager'] or not self._has_read('repair.order'):
            return False
        dom = (
            self._service_repair_domain(role, service_employee_id, service_job_type)
            + [('state', 'in', ('draft', 'confirmed'))]
        )
        rows = self.env['repair.order']._read_group(dom, ['user_id'], ['__count'])
        sorted_rows = sorted(rows, key=lambda r: (0 if not r[0] else 1, -r[1]))[:10]
        labels, data, actions = [], [], []
        for user_rec, cnt in sorted_rows:
            label = user_rec.name if user_rec else _('Unassigned')
            u_dom = dom + [('user_id', '=', user_rec.id if user_rec else False)]
            labels.append(label)
            data.append(cnt)
            actions.append({'name': _('Open Repairs: %s', label), 'res_model': 'repair.order', 'domain': u_dom})
        return {
            'labels': labels,
            'data': data,
            'actions': actions,
            'color': '#0891b2',
        }

    @api.model
    def _build_service_completed_by_employee_chart(self, role, start_utc, end_utc, service_employee_id=False, service_job_type=''):
        """Build Completed Repairs by Service Employee in selected period (Service Manager only)."""
        if not (role['can_service_manager'] and role['service_only']) or not self._has_read('repair.order'):
            return False
        dom = (
            self._service_repair_domain(role, service_employee_id, service_job_type)
            + [('state', '=', 'done')]
            + self._date_domain('write_date', start_utc, end_utc)
        )
        rows = self.env['repair.order']._read_group(dom, ['user_id'], ['__count'])
        sorted_rows = sorted(rows, key=lambda r: r[1], reverse=True)[:10]
        labels, data, actions = [], [], []
        for user_rec, cnt in sorted_rows:
            label = user_rec.name if user_rec else _('Unassigned')
            u_dom = dom + [('user_id', '=', user_rec.id if user_rec else False)]
            labels.append(label)
            data.append(cnt)
            actions.append({'name': _('Completed Repairs: %s', label), 'res_model': 'repair.order', 'domain': u_dom})
        return {
            'labels': labels,
            'data': data,
            'actions': actions,
            'color': '#16a34a',
        }

    @api.model
    def _build_service_repairs_table(self, role, service_employee_id=False, service_job_type=''):
        """Build Active Repair Orders queue table for Service Manager and Service Employee."""
        if not role['service_only'] or not self._has_read('repair.order'):
            return []
        RO = self.env['repair.order']
        dom = (
            self._service_repair_domain(role, service_employee_id, service_job_type)
            + [('state', 'in', ('draft', 'confirmed'))]
        )
        repairs = RO.search(dom, order='priority desc, schedule_date asc, id desc', limit=12)
        now_dt = fields.Datetime.now()
        tz = self._user_tz()
        rows = []
        for ro in repairs:
            if ro.is_automobile_customisation:
                job_pill = {'label': _('Customisation'), 'tone': 'info'}
            elif ro.automobile_pdi_id:
                job_pill = {'label': _('Failed PDI'), 'tone': 'danger'}
            elif ro.automobile_license_plate_id:
                job_pill = {'label': _('HSRP Fitment'), 'tone': 'warning'}
            else:
                job_pill = {'label': _('General'), 'tone': 'neutral'}

            if ro.state == 'confirmed':
                state_pill = {'label': _('Confirmed'), 'tone': 'info'}
            elif ro.state == 'done':
                state_pill = {'label': _('Done'), 'tone': 'success'}
            else:
                state_pill = {'label': _('New'), 'tone': 'warning'}

            if not ro.move_ids:
                parts_pill = {'label': _('No parts'), 'tone': 'neutral'}
            elif ro.is_parts_available:
                parts_pill = {'label': _('Ready'), 'tone': 'success'}
            else:
                parts_pill = {'label': _('Waiting'), 'tone': 'danger'}

            is_overdue = bool(ro.schedule_date and ro.schedule_date < now_dt)
            sched_str = '-'
            if ro.schedule_date:
                local_dt = pytz.UTC.localize(ro.schedule_date).astimezone(tz)
                sched_str = local_dt.strftime('%d %b %Y')

            if ro.fleet_vehicle_id:
                vehicle_label = ro.fleet_vehicle_id.display_name
            elif ro.product_id:
                vehicle_label = ro.product_id.display_name
            else:
                vehicle_label = '-'

            rows.append({
                'id': ro.id,
                'name': ro.name,
                'vehicle_label': vehicle_label,
                'vin': ro.fleet_vin_sn or '',
                'partner_name': ro.partner_id.name or '-',
                'job_type': job_pill,
                'assigned_name': ro.user_id.name if ro.user_id else '',
                'is_urgent': ro.priority == '1',
                'schedule_date': sched_str,
                'is_overdue': is_overdue,
                'parts': parts_pill,
                'state': state_pill,
            })
        return rows

    @api.model
    def _pill_for_state(self, kind, val):
        """Map operational readiness states to pill label + semantic tone (never color-only)."""
        if kind == 'pdi':
            if val == 'passed':
                return {'label': _('Done'), 'tone': 'success'}
            if val == 'failed':
                return {'label': _('Failed'), 'tone': 'danger'}
            if val == 'submitted':
                return {'label': _('Review'), 'tone': 'warning'}
            return {'label': _('Pending'), 'tone': 'warning'}
        if kind == 'insurance':
            if val == 'issued':
                return {'label': _('Done'), 'tone': 'success'}
            if val == 'rejected':
                return {'label': _('Rejected'), 'tone': 'danger'}
            return {'label': _('Pending'), 'tone': 'warning'}
        if kind == 'rto':
            if val == 'completed':
                return {'label': _('Done'), 'tone': 'success'}
            if val == 'cancelled':
                return {'label': _('Cancelled'), 'tone': 'danger'}
            return {'label': _('Pending'), 'tone': 'warning'}
        if kind == 'plate':
            if val == 'affixed':
                return {'label': _('Done'), 'tone': 'success'}
            return {'label': _('Pending'), 'tone': 'warning'}
        if kind == 'rc':
            if val == 'digital_issued':
                return {'label': _('Done'), 'tone': 'success'}
            return {'label': _('Pending'), 'tone': 'warning'}
        if kind == 'delivery':
            if val == 'ready':
                return {'label': _('Ready'), 'tone': 'success'}
            return {'label': _('Pending'), 'tone': 'warning'}
        if kind == 'payment':
            return {'label': _('Paid'), 'tone': 'success'} if val else {'label': _('Unpaid'), 'tone': 'warning'}
        return {'label': _('Pending'), 'tone': 'warning'}

    @api.model
    def _build_delivery_readiness(self, role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id):
        """Build role-scoped Delivery Readiness table for active confirmed orders."""
        if not role['can_crm_sales'] or not self._has_read('sale.order'):
            return []
        dom = [
            ('is_automobile_order', '=', True),
            ('state', '=', 'sale'),
        ] + self._common_domain('sale.order', salesperson_id, category_id, vehicle_model_id, vehicle_variant_id)
        orders = self.env['sale.order'].search(dom, order='date_order desc, id desc', limit=25)
        cols = role['readiness_columns']
        rows = []
        for order in orders:
            outgoing = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel')
            if outgoing and all(p.state == 'done' for p in outgoing):
                continue
            delivery_state = 'ready' if (outgoing and any(p.state == 'assigned' for p in outgoing)) else 'pending'
            entry = {
                'id': order.id,
                'name': order.name,
                'partner_name': order.partner_id.name or '-',
                'salesperson_name': (order.user_id.name or '-') if cols['show_salesperson'] else False,
                'pdi': self._pill_for_state('pdi', order.pdi_state) if cols['show_pdi'] else False,
                'insurance': self._pill_for_state('insurance', order.insurance_policy_state) if cols['show_insurance'] else False,
                'rto': self._pill_for_state('rto', order.rto_state) if cols['show_rto'] else False,
                'plate': self._pill_for_state('plate', order.rto_plate_state) if cols['show_rto'] else False,
                'rc': self._pill_for_state('rc', order.rto_rc_state) if cols['show_rto'] else False,
                'delivery': self._pill_for_state('delivery', delivery_state) if cols['show_delivery'] else False,
                'payment': self._pill_for_state('payment', order.is_customer_invoice_paid) if cols['show_payment'] else False,
            }
            rows.append(entry)
            if len(rows) >= 8:
                break
        return rows

    @api.model
    def get_dashboard_data(self, filters=None):
        """Return full role-filtered Dealership Overview dashboard payload."""
        filters = dict(filters or {})
        period = filters.get('period') or 'this_month'
        category_id = int(filters['category_id']) if filters.get('category_id') else False

        role = self._get_role_profile()
        if role['salesperson_restricted']:
            salesperson_id = self.env.user.id
            vehicle_model_id = False
            vehicle_variant_id = False
        else:
            salesperson_id = int(filters['salesperson_id']) if filters.get('salesperson_id') else False
            vehicle_model_id = int(filters['vehicle_model_id']) if (role['is_manager'] and filters.get('vehicle_model_id')) else False
            vehicle_variant_id = int(filters['vehicle_variant_id']) if (role['is_manager'] and vehicle_model_id and filters.get('vehicle_variant_id')) else False

        raw_svc_emp = filters.get('service_employee_id') or ''
        if role['service_emp_restricted']:
            service_employee_id = self.env.user.id
        elif role['can_service_manager'] and raw_svc_emp:
            service_employee_id = 'unassigned' if str(raw_svc_emp) == 'unassigned' else int(raw_svc_emp)
        else:
            service_employee_id = False
        service_job_type = (filters.get('service_job_type') or '') if role['can_service'] else ''

        start_utc, end_utc, prev_s_utc, prev_e_utc = self._get_period_bounds(period)
        action_queue = self._build_action_queue(
            role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id,
            service_employee_id=service_employee_id, service_job_type=service_job_type,
        )
        kpis = self._build_kpis(
            role, start_utc, end_utc, prev_s_utc, prev_e_utc,
            salesperson_id, category_id, vehicle_model_id, vehicle_variant_id, action_queue,
            service_employee_id=service_employee_id, service_job_type=service_job_type,
        )

        return {
            'role': role,
            'applied_filters': {
                'period': period,
                'salesperson_id': salesperson_id or '',
                'category_id': category_id or '',
                'vehicle_model_id': vehicle_model_id or '',
                'vehicle_variant_id': vehicle_variant_id or '',
                'service_employee_id': service_employee_id or '',
                'service_job_type': service_job_type or '',
            },
            'filter_options': self._get_filter_options(role, category_id=category_id, vehicle_model_id=vehicle_model_id),
            'kpis': kpis,
            'charts': {
                'orders_vs_deliveries': self._build_trend_chart(role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id),
                'sales_funnel': self._build_funnel_chart(role, start_utc, end_utc, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id),
                'quotation_stages': self._build_quotation_stages_chart(role, start_utc, end_utc, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id),
                'pdi_status': self._build_pdi_chart(role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id),
                'rto_pipeline': self._build_rto_chart(role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id),
                'stock_by_category': self._build_stock_chart(role, category_id, vehicle_model_id, vehicle_variant_id),
                'orders_by_salesperson': self._build_salesperson_chart(role, start_utc, end_utc, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id),
                'trade_in_by_state': self._build_trade_in_chart(role),
                'service_trend': self._build_service_trend_chart(role, service_employee_id=service_employee_id, service_job_type=service_job_type),
                'service_by_type': self._build_service_by_type_chart(role, start_utc, end_utc, service_employee_id=service_employee_id, service_job_type=service_job_type),
                'service_status': self._build_service_status_chart(role, start_utc, end_utc, service_employee_id=service_employee_id, service_job_type=service_job_type),
                'service_by_employee': self._build_service_by_employee_chart(role, service_employee_id=service_employee_id, service_job_type=service_job_type),
                'service_completed_by_employee': self._build_service_completed_by_employee_chart(role, start_utc, end_utc, service_employee_id=service_employee_id, service_job_type=service_job_type),
            },
            'delivery_readiness': self._build_delivery_readiness(role, salesperson_id, category_id, vehicle_model_id, vehicle_variant_id),
            'service_repairs': self._build_service_repairs_table(role, service_employee_id=service_employee_id, service_job_type=service_job_type),
            'action_queue': action_queue,
        }
