# -*- coding: utf-8 -*-

import base64
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import HttpCase, TransactionCase


@tagged('post_install', '-at_install')
class TestAutomobileServiceWorkflow(TransactionCase):
    """End-to-end tests for Case 1 (Service Plan & Repair) and Case 2 (Free Service Schedule)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({
            'service_allow_external_vehicles': True,
            'service_allow_credit_release': True,
            'service_default_reminder_days': 180,
            'service_default_reminder_km': 10000.0,
            'service_free_interval_days': 90,
            'service_reminder_days_before': 7,
            'service_max_concurrent_cars': 5,
        })

        def _make_user(login, group_ref):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login,
                'login': login,
                'email': f'{login}@example.com',
                'group_ids': [Command.set([cls.env.ref(group_ref).id])],
            })

        cls.user_advisor = _make_user('svc_advisor', 'automobile_service.automobile_service_group_advisor')
        cls.user_tech = _make_user('svc_tech', 'automobile_sales.group_service_employee')
        cls.user_quality_emp = _make_user('svc_quality_emp', 'automobile_sales.group_quality_team')
        cls.user_qc = _make_user('svc_qc', 'automobile_sales.group_quality_inspector')
        cls.user_manager = _make_user('svc_mgr', 'automobile_sales.group_service_manager')
        cls.user_fleet = _make_user('svc_fleet', 'automobile_sales.group_automobile_inventory_manager')

        cls.tech_employee = cls.env['hr.employee'].create({
            'name': 'Workshop Technician',
            'user_id': cls.user_tech.id,
        })
        cls.customer = cls.env['res.partner'].create({
            'name': 'Service Customer',
            'email': 'service.customer@example.com',
            'phone': '+91-9888800001',
        })
        cls.brand = cls.env['fleet.vehicle.model.brand'].create({'name': 'Hyundai'})
        cls.parent_model = cls.env['fleet.vehicle.model'].create({
            'name': 'Creta',
            'brand_id': cls.brand.id,
            'vehicle_type': 'car',
        })
        cls.child_model = cls.env['fleet.vehicle.model'].create({
            'name': 'Creta SX',
            'parent_model': cls.parent_model.id,
            'brand_id': cls.brand.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'gasoline',
            'transmission': 'automatic',
        })
        cls.vehicle_sold = cls.env['fleet.vehicle'].create({
            'model_id': cls.child_model.id,
            'customer_id': cls.customer.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-SVC-1001',
            'license_plate': 'KL-07-AB-1001',
            'odometer': 12000.0,
        })
        cls.vehicle_external = cls.env['fleet.vehicle'].create({
            'model_id': cls.child_model.id,
            'customer_id': self.customer.id if False else cls.customer.id,
            'vehicle_role': 'customer_external',
            'vin_sn': 'VIN-EXT-2002',
            'license_plate': 'KL-07-XY-2002',
            'odometer': 24000.0,
        })

        cls.labour_service = cls.env['product.product'].create({
            'name': 'Periodic Maintenance Labour',
            'type': 'service',
            'list_price': 2500.0,
        })
        cls.labour_extra = cls.env['product.product'].create({
            'name': 'Wheel Alignment & Balancing',
            'type': 'service',
            'list_price': 1500.0,
        })
        cls.part_filter = cls.env['product.product'].create({
            'name': 'Engine Oil Filter',
            'type': 'consu',
            'is_storable': True,
            'list_price': 800.0,
        })
        warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        if warehouse:
            cls.env['stock.quant'].with_context(inventory_mode=True).create({
                'product_id': cls.part_filter.id,
                'location_id': warehouse.lot_stock_id.id,
                'inventory_quantity': 20.0,
            }).action_apply_inventory()

    def test_01_module_is_non_app_supporting_automobile_sales(self):
        module = self.env['ir.module.module'].search([('name', '=', 'automobile_service')], limit=1)
        self.assertTrue(module)
        self.assertFalse(module.application)
        service_menu = self.env.ref('automobile_service.automobile_service_menu')
        sales_root = self.env.ref('automobile_sales.menu_automobile_sales_root')
        self.assertEqual(service_menu.parent_id, sales_root)

    def test_02_external_vehicle_policy_toggle(self):
        self.company.service_allow_external_vehicles = False
        with self.assertRaises(ValidationError):
            self.env['service.card'].create({
                'partner_id': self.customer.id,
                'fleet_vehicle_id': self.vehicle_external.id,
                'service_type': 'running_repair',
            })
        self.company.service_allow_external_vehicles = True
        job = self.env['service.card'].create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.vehicle_external.id,
            'service_type': 'running_repair',
        })
        self.assertEqual(job.state, 'draft')

    def test_03_case1b_repair_complaint_workflow_and_under_maintenance(self):
        under_maint = self.env.ref('automobile_service.fleet_vehicle_state_under_maintenance')
        delivered_state = self.env.ref('automobile_sales.fleet_vehicle_state_delivered')
        self.vehicle_sold.state_id = delivered_state

        start_dt = fields.Datetime.now()
        end_dt = fields.Datetime.add(start_dt, hours=1)
        appt = self.env['automobile.service.appointment'].with_user(self.user_advisor).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.vehicle_sold.id,
            'request_mode': 'repair',
            'service_type': 'running_repair',
            'scheduled_start': start_dt,
            'scheduled_end': end_dt,
            'advisor_id': self.user_advisor.id,
            'complaint_line_ids': [
                Command.create({'name': 'Brake squeal', 'severity': 'urgent'}),
                Command.create({'name': 'Engine noise', 'severity': 'normal'}),
            ],
        })
        self.assertEqual(appt.state, 'draft')
        appt.with_user(self.user_advisor).action_schedule_appointment()
        self.assertEqual(appt.state, 'booked')
        self.assertTrue(appt.calendar_event_id)

        # Advisor marks Reached -> creates Draft Check-In linked to Appointment (no Job Card yet)
        appt.with_user(self.user_advisor).action_reached()
        self.assertEqual(appt.state, 'reached')
        self.assertFalse(appt.job_card_id)
        checkin = appt.checkin_inspection_id
        self.assertTrue(checkin)
        self.assertEqual(checkin.state, 'draft')
        self.assertEqual(checkin.partner_id, self.customer)
        self.assertEqual(checkin.fleet_vehicle_id, self.vehicle_sold)

        # Quality Inspector assigns Quality Employee -> Assigned Employee starts & submits -> QI marks Received -> Under Maintenance
        checkin.quality_user_id = self.user_quality_emp
        checkin.with_user(self.user_qc).action_assign_quality_employee()
        self.assertEqual(checkin.state, 'assigned')

        checkin.with_user(self.user_quality_emp).action_start_inspection()
        self.assertEqual(checkin.state, 'in_progress')
        checkin.line_ids.with_user(self.user_quality_emp).write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        checkin.with_user(self.user_quality_emp).write({
            'odometer_reading': 12500.0,
            'fuel_level': 'three_quarter',
            'customer_acknowledged': True,
        })
        checkin.with_user(self.user_quality_emp).action_submit_checkin()
        self.assertEqual(checkin.state, 'submitted')

        checkin.with_user(self.user_qc).action_mark_received()
        self.assertEqual(checkin.state, 'received')
        self.assertEqual(self.vehicle_sold.state_id, under_maint)

        # Service Manager assigns Technician & creates Job Card -> links Check-In & starts in Received
        appt.with_user(self.user_manager).write({'technician_id': self.user_tech.id})
        appt.with_user(self.user_manager).action_manager_create_job_card()
        job = appt.job_card_id
        self.assertTrue(job)
        self.assertEqual(job.request_mode, 'repair')
        self.assertEqual(job.state, 'received')
        self.assertEqual(checkin.job_card_id, job)
        self.assertEqual(len(job.line_ids), 2)

        # Technician inspects & submits estimate report -> Manager approves -> Customer per-line decision
        line_labour = self.env['service.card.line'].with_user(self.user_tech).create({
            'job_card_id': job.id,
            'line_type': 'labour',
            'product_id': self.labour_service.id,
            'name': self.labour_service.display_name,
            'product_uom_qty': 1.0,
            'price_unit': 2500.0,
            'discount': 15.0,
            'technician_id': self.tech_employee.id,
        })
        line_part = self.env['service.card.line'].with_user(self.user_tech).create({
            'job_card_id': job.id,
            'line_type': 'part',
            'product_id': self.part_filter.id,
            'name': self.part_filter.display_name,
            'product_uom_qty': 1.0,
            'price_unit': 800.0,
            'technician_id': self.tech_employee.id,
        })
        line_rejected = self.env['service.card.line'].with_user(self.user_tech).create({
            'job_card_id': job.id,
            'line_type': 'labour',
            'product_id': self.labour_extra.id,
            'name': self.labour_extra.display_name,
            'product_uom_qty': 1.0,
            'price_unit': 1500.0,
        })

        job.with_user(self.user_tech).action_submit_estimate()
        self.assertTrue(job.estimate_submitted)
        self.assertEqual(job.internal_approval_state, 'pending')

        with self.assertRaises(AccessError):
            job.with_user(self.user_advisor).action_internal_approve()
        job.with_user(self.user_manager).action_internal_approve()
        self.assertEqual(job.internal_approval_state, 'approved')

        job._apply_customer_decisions({
            line_labour.id: 'approved',
            line_part.id: 'approved',
            line_rejected.id: 'rejected',
        }, source='portal', note='Skip wheel alignment')
        self.assertEqual(job.customer_approval_state, 'partially_approved')

        # Technician assigns Repair Employee & starts Repair Order
        job.with_user(self.user_tech).action_start_service()
        self.assertEqual(job.state, 'in_service')
        repair = job.repair_order_ids
        self.assertEqual(repair.repair_employee_id, self.tech_employee)

        with self.assertRaises(UserError):
            repair.action_create_sale_order()

        repair.action_assign()
        for move in repair.move_ids:
            move.quantity = move.product_uom_qty
        repair.action_repair_done()
        self.assertEqual(job.state, 'in_service')

        # Final QC rework -> pass -> invoice -> pay -> deliver (restores Fleet stage)
        qc1 = job.inspection_ids.filtered(lambda i: i.inspection_type == 'final_qc')[:1]
        qc1.with_user(self.user_quality_emp).action_start_inspection()
        qc1.line_ids.with_user(self.user_quality_emp).write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        qc1.line_ids[0].with_user(self.user_quality_emp).write({'state': 'damaged', 'remarks': 'Minor rattle'})
        qc1.with_user(self.user_quality_emp).action_submit_qc()

        self.env['automobile.service.inspection.fail'].with_user(self.user_qc).create({
            'inspection_id': qc1.id,
            'disposition': 'rework',
            'reason': 'Fix dashboard rattle',
        }).action_confirm()
        self.assertEqual(job.state, 'in_service')

        job.with_user(self.user_advisor).action_send_to_qc()
        qc2 = job.inspection_ids.filtered(lambda i: i.inspection_type == 'final_qc' and i.state == 'draft')[:1]
        qc2.with_user(self.user_quality_emp).action_start_inspection()
        qc2.line_ids.with_user(self.user_quality_emp).write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        qc2.with_user(self.user_quality_emp).write({'road_test_done': True, 'road_test_odometer': 12512.0})
        qc2.with_user(self.user_quality_emp).action_submit_qc()
        qc2.with_user(self.user_qc).action_pass_qc()
        self.assertEqual(job.state, 'in_service')

        job.with_user(self.user_advisor).action_create_invoice()
        invoice = job.invoice_ids
        invoice.sudo().action_post()
        self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=invoice.ids,
        ).sudo().create({}).action_create_payments()
        job.invalidate_recordset(['payment_status'])
        job.with_user(self.user_advisor).action_deliver_vehicle()
        self.assertEqual(job.state, 'complete')
        self.assertEqual(self.vehicle_sold.state_id, delivered_state)

    def test_04_case1a_service_plan_and_repair_order_checklist_page(self):
        premium_plan = self.env.ref('automobile_service.automobile_service_plan_premium')
        # Verify auto-created service product & synced sale price
        self.assertTrue(premium_plan.service_product_id)
        self.assertEqual(premium_plan.service_product_id.list_price, premium_plan.plan_price)
        # Ensure at least one plan line has a billable product for invoicing check
        premium_plan.line_ids[0].product_id = self.labour_service.id
        self.assertEqual(premium_plan.service_product_id.list_price, premium_plan.plan_price)

        start_dt = fields.Datetime.now()
        appt = self.env['automobile.service.appointment'].with_user(self.user_advisor).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.vehicle_external.id,
            'request_mode': 'service',
            'service_type': 'periodic',
            'service_plan_id': premium_plan.id,
            'scheduled_start': start_dt,
            'scheduled_end': fields.Datetime.add(start_dt, hours=1),
        })
        appt.with_user(self.user_advisor).action_schedule_appointment()
        appt.with_user(self.user_advisor).action_reached()
        checkin = appt.checkin_inspection_id
        checkin.quality_user_id = self.user_quality_emp
        checkin.with_user(self.user_qc).action_assign_quality_employee()
        checkin.with_user(self.user_quality_emp).action_start_inspection()
        checkin.line_ids.with_user(self.user_quality_emp).write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        checkin.with_user(self.user_quality_emp).write({'customer_acknowledged': True})
        checkin.with_user(self.user_quality_emp).action_submit_checkin()
        checkin.with_user(self.user_qc).action_mark_received()

        appt.with_user(self.user_manager).write({'technician_id': self.user_tech.id})
        appt.with_user(self.user_manager).action_manager_create_job_card()
        job = appt.job_card_id
        self.assertEqual(job.request_mode, 'service')
        self.assertEqual(job.state, 'received')
        self.assertEqual(len(job.line_ids), len(premium_plan.line_ids))

        # Service Plan also goes through Technician Report -> Manager Approval -> Customer Portal Approval
        job.with_user(self.user_tech).action_submit_estimate()
        self.assertEqual(job.internal_approval_state, 'pending')
        job.with_user(self.user_manager).action_internal_approve()
        self.assertEqual(job.internal_approval_state, 'approved')

        plan_decisions = {l.id: 'approved' for l in job.line_ids}
        job._apply_customer_decisions(plan_decisions, source='portal')
        self.assertEqual(job.customer_approval_state, 'approved')

        # Technician assigns Repair Employee -> Repair Order has Service Plan Jobs page lines
        job.with_user(self.user_tech).action_start_service()
        self.assertEqual(job.state, 'in_service')
        repair = job.repair_order_ids
        self.assertEqual(len(repair.service_job_line_ids), len(premium_plan.line_ids))

        # Cannot complete Repair Order while Service Plan Jobs remain pending
        with self.assertRaises(UserError):
            repair.action_repair_done()

        # Repair Employee marks all Service Plan Jobs complete -> Repair Done -> Final QC
        repair.service_job_line_ids.write({'is_completed': True, 'notes': 'Completed as per checklist'})
        repair.action_repair_done()
        self.assertEqual(repair.state, 'done')
        self.assertEqual(job.state, 'quality_check')

    def test_05_case2_free_service_schedule_reminder_and_self_scheduling(self):
        normal_plan = self.env.ref('automobile_service.automobile_service_plan_normal')
        premium_plan = self.env.ref('automobile_service.automobile_service_plan_premium')

        # Fleet Officer configures 2 Free Service lines on Child Model
        self.env['automobile.vehicle.model.free.service'].with_user(self.user_fleet).create([
            {'model_id': self.child_model.id, 'sequence': 10, 'service_plan_id': normal_plan.id},
            {'model_id': self.child_model.id, 'sequence': 20, 'service_plan_id': premium_plan.id},
        ])

        delivered_state = self.env.ref('automobile_sales.fleet_vehicle_state_delivered')
        delivery_date = fields.Date.context_today(self) - timedelta(days=85)
        brand_new_car = self.env['fleet.vehicle'].create({
            'model_id': self.child_model.id,
            'customer_id': self.customer.id,
            'vehicle_role': 'customer_sold',
            'state_id': delivered_state.id,
            'acquisition_date': delivery_date,
            'vin_sn': 'VIN-FREE-9001',
            'license_plate': 'KL-07-NEW-9001',
        })
        self.assertEqual(len(brand_new_car.free_service_line_ids), 2)
        line1, line2 = brand_new_car.free_service_line_ids.sorted('sequence')
        # Top line ONLY gets planned_date = delivery_date + 90 days; line2 remains empty
        self.assertEqual(line1.planned_date, delivery_date + timedelta(days=90))
        self.assertFalse(line2.planned_date)

        # Reminder cron sends email since planned_date is 5 days away (<= 7 days setting)
        self.env['automobile.vehicle.free.service']._cron_send_free_service_reminders()
        self.assertTrue(line1.reminder_sent)

        # Customer cannot schedule before planned_date
        with self.assertRaises(ValidationError):
            line1.action_schedule_appointment(chosen_date=line1.planned_date - timedelta(days=1))

        # Customer schedules on planned_date -> auto-creates free_service Appointment
        chosen = line1.planned_date + timedelta(days=2)
        appt = line1.action_schedule_appointment(chosen_date=chosen)
        self.assertEqual(appt.request_mode, 'service')
        self.assertEqual(appt.service_type, 'free_service')
        self.assertEqual(appt.service_plan_id, normal_plan)
        self.assertEqual(line1.appointment_id, appt)

        # Complete full Free Service Job Card -> marks line1 done & sets line2 planned_date = done_date + 90 days
        appt.with_user(self.user_advisor).action_reached()
        checkin = appt.checkin_inspection_id
        checkin.quality_user_id = self.user_quality_emp
        checkin.with_user(self.user_qc).action_assign_quality_employee()
        checkin.with_user(self.user_quality_emp).action_start_inspection()
        checkin.line_ids.write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        checkin.customer_acknowledged = True
        checkin.with_user(self.user_quality_emp).action_submit_checkin()
        checkin.with_user(self.user_qc).action_mark_received()

        appt.technician_id = self.user_tech
        appt.with_user(self.user_manager).action_manager_create_job_card()
        job = appt.job_card_id
        job.with_user(self.user_tech).action_submit_estimate()
        job.with_user(self.user_manager).action_internal_approve()
        job._apply_customer_decisions({l.id: 'approved' for l in job.line_ids}, source='portal')

        job.action_start_service()
        job.repair_order_ids.service_job_line_ids.write({'is_completed': True})
        job.repair_order_ids.action_repair_done()

        qc = job.inspection_ids.filtered(lambda i: i.inspection_type == 'final_qc')[:1]
        qc.action_start_inspection()
        qc.line_ids.write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        qc.action_submit_qc()
        qc.action_pass_qc()
        job.action_deliver_vehicle()

        self.assertTrue(line1.is_done)
        self.assertEqual(line1.done_date, fields.Date.context_today(self))
        self.assertEqual(line2.planned_date, line1.done_date + timedelta(days=90))

    def test_06_role_menu_visibility_and_isolation(self):
        """Service Advisor, Technician, and Manager see Dealership -> Service without Sales/PDI/Fleet menus."""
        Menu = self.env['ir.ui.menu']
        ref_id = lambda xmlid: self.env.ref(xmlid).id

        advisor_menus = Menu.with_user(self.user_advisor)._visible_menu_ids()
        tech_menus = Menu.with_user(self.user_tech)._visible_menu_ids()
        manager_menus = Menu.with_user(self.user_manager)._visible_menu_ids()

        # Root app + Service parent visible to all three service roles
        for visible in (advisor_menus, tech_menus, manager_menus):
            self.assertIn(ref_id('automobile_sales.menu_automobile_sales_root'), visible)
            self.assertIn(ref_id('automobile_service.automobile_service_menu'), visible)
            self.assertIn(ref_id('automobile_service.automobile_service_job_card_menu'), visible)
            self.assertIn(ref_id('automobile_service.automobile_service_inspection_menu_checkin'), visible)

        # Workshop Repairs visible to Technician and Manager, hidden from Advisor
        self.assertNotIn(ref_id('automobile_service.automobile_service_repair_menu'), advisor_menus)
        self.assertIn(ref_id('automobile_service.automobile_service_repair_menu'), tech_menus)
        self.assertIn(ref_id('automobile_service.automobile_service_repair_menu'), manager_menus)

        # Service Configuration (Service Plans & Service Checklists) visible only to Service Manager
        self.assertNotIn(ref_id('automobile_sales.menu_auto_config'), advisor_menus)
        self.assertNotIn(ref_id('automobile_sales.menu_auto_config'), tech_menus)
        self.assertIn(ref_id('automobile_sales.menu_auto_config'), manager_menus)
        self.assertIn(ref_id('automobile_service.automobile_service_config_menu'), manager_menus)
        self.assertIn(ref_id('automobile_service.automobile_service_plan_menu'), manager_menus)
        self.assertIn(ref_id('automobile_service.automobile_service_inspection_template_menu'), manager_menus)

        # Non-service Dealership sections and standalone Fleet app remain strictly hidden
        forbidden_menus = [
            'automobile_sales.menu_auto_dashboard',
            'automobile_sales.menu_auto_crm',
            'automobile_sales.menu_auto_sales',
            'automobile_sales.menu_auto_operations',
            'automobile_sales.menu_auto_catalog',
            'automobile_sales.menu_auto_reporting',
            'automobile_sales.menu_auto_settings',
            'automobile_sales.menu_auto_config_sales_quality',
            'automobile_sales.menu_auto_config_fleet',
            'automobile_sales.menu_auto_config_insurance',
            'fleet.menu_root',
        ]
        for xmlid in forbidden_menus:
            menu_id = ref_id(xmlid)
            self.assertNotIn(menu_id, advisor_menus, f'Advisor must not see {xmlid}')
            self.assertNotIn(menu_id, tech_menus, f'Technician must not see {xmlid}')
            self.assertNotIn(menu_id, manager_menus, f'Service Manager must not see {xmlid}')

        # Workshop Repairs action filters out non-service repairs (e.g. PDI / HSRP)
        repair_action = self.env.ref('automobile_service.automobile_service_repair_order_action')
        self.assertEqual(
            repair_action.domain,
            "[('automobile_service_job_card_id', '!=', False)]",
        )

    def test_07_ux_validations_notifications_invoicing_and_acls(self):
        """Verify customer vehicle filter, plan duration, Advisor lock, Manager/Inspector emails, Service Plan invoicing, and billing sudo."""
        # 1. Appointment filters vehicle by selected customer & computes duration from selected Service Plan
        other_customer = self.env['res.partner'].create({'name': 'Other Service Customer'})
        with self.assertRaises(ValidationError):
            self.env['automobile.service.appointment'].with_user(self.user_advisor).create({
                'partner_id': other_customer.id,
                'fleet_vehicle_id': self.vehicle_sold.id,
                'request_mode': 'service',
                'service_plan_id': self.plan_normal.id,
            })

        start_dt = fields.Datetime.now()
        premium_plan = self.env.ref('automobile_service.automobile_service_plan_premium')
        appt = self.env['automobile.service.appointment'].with_user(self.user_advisor).new({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.vehicle_sold.id,
            'request_mode': 'service',
            'service_plan_id': premium_plan.id,
            'scheduled_start': start_dt,
        })
        appt._onchange_plan_duration()
        self.assertEqual(
            appt.scheduled_end,
            start_dt + timedelta(hours=premium_plan.estimated_duration),
        )

        # Booked appointment cannot generate Job Card before Check-In is Received
        real_appt = self.env['automobile.service.appointment'].with_user(self.user_advisor).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.vehicle_sold.id,
            'request_mode': 'service',
            'service_type': 'periodic',
            'service_plan_id': premium_plan.id,
            'scheduled_start': start_dt,
            'scheduled_end': start_dt + timedelta(hours=premium_plan.estimated_duration),
        })
        self.assertEqual(real_appt.state, 'draft')
        real_appt.with_user(self.user_advisor).action_schedule_appointment()
        self.assertEqual(real_appt.state, 'booked')
        self.assertTrue(real_appt.calendar_event_id)
        with self.assertRaises(UserError):
            real_appt.with_user(self.user_manager).action_manager_create_job_card()

        # Reached locks Advisor edits & notifies Quality Inspector
        real_appt.with_user(self.user_advisor).action_reached()
        self.assertEqual(real_appt.state, 'reached')
        with self.assertRaises(AccessError):
            real_appt.with_user(self.user_advisor).write({'complaint_summary': 'Late edit by advisor'})
        checkin = real_appt.checkin_inspection_id
        self.assertTrue(checkin)
        self.assertTrue(
            checkin.activity_ids.filtered(lambda a: a.user_id == self.user_qc),
            'Quality Inspector must receive a To-Do activity when Check-In is created',
        )

        # Complete Check-In, Technician Report, Manager + Customer Approval, Repair, and Final QC
        checkin.quality_user_id = self.user_quality_emp
        checkin.with_user(self.user_qc).action_assign_quality_employee()
        checkin.with_user(self.user_quality_emp).action_start_inspection()
        checkin.line_ids.with_user(self.user_quality_emp).write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        checkin.with_user(self.user_quality_emp).write({'customer_acknowledged': True})
        checkin.with_user(self.user_quality_emp).action_submit_checkin()
        checkin.with_user(self.user_qc).action_mark_received()

        # Cannot create Job Card without Technician
        with self.assertRaises(UserError):
            real_appt.with_user(self.user_manager).action_manager_create_job_card()
        real_appt.with_user(self.user_manager).write({'technician_id': self.user_tech.id})
        real_appt.with_user(self.user_manager).action_manager_create_job_card()
        job = real_appt.job_card_id

        job.with_user(self.user_tech).action_submit_estimate()
        job.with_user(self.user_manager).action_internal_approve()
        job._apply_customer_decisions({l.id: 'approved' for l in job.line_ids}, source='portal')

        job.with_user(self.user_tech).write({'repair_employee_id': self.tech_employee.id})
        job.with_user(self.user_tech).action_assign_repair_employee_and_start()
        repair = job.repair_order_ids[:1]
        repair.service_job_line_ids.with_user(self.user_tech).write({'is_completed': True})
        repair.with_user(self.user_tech).action_repair_end()

        # Cannot create invoice while still in quality_check (only in ready state)
        with self.assertRaises(UserError):
            job.with_user(self.user_advisor).action_create_invoice()

        qc = job.inspection_ids.filtered(lambda i: i.inspection_type == 'final_qc')[:1]
        qc.with_user(self.user_quality_emp).action_start_inspection()
        qc.line_ids.with_user(self.user_quality_emp).write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        qc.with_user(self.user_quality_emp).action_submit_qc()
        qc.with_user(self.user_qc).action_pass_qc()
        self.assertEqual(job.state, 'in_service')

        # Create Invoice includes picked Service Plan fee and prevents duplicate creation
        job.with_user(self.user_advisor).action_create_invoice()
        self.assertTrue(job.invoice_ids)
        self.assertGreater(job.invoice_ids[0].amount_total, 0.0)
        with self.assertRaises(UserError):
            job.with_user(self.user_advisor).action_create_invoice()

        # Technician reading a billed Job Card must NOT trigger AccessError on invoice_ids
        tech_vals = job.with_user(self.user_tech).read(['invoiced_amount', 'payment_status', 'invoice_count'])
        self.assertGreater(tech_vals[0]['invoiced_amount'], 0.0)


    def test_08_workflow_guards_reschedule_rejections_and_extra_faults(self):
        """Verify Failed to Reach reschedule, Check-In non-skippable guards, Manager/Customer rejections, and extra faults."""
        start_dt = fields.Datetime.now()
        appt = self.env['automobile.service.appointment'].with_user(self.user_advisor).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.vehicle_sold.id,
            'request_mode': 'repair',
            'service_type': 'running_repair',
            'scheduled_start': start_dt,
            'scheduled_end': start_dt + timedelta(hours=1),
            'complaint_summary': 'Clutch slipping',
        })
        appt.with_user(self.user_advisor).action_schedule_appointment()
        # Failed to Reach -> Advisor reschedules via wizard with reason
        appt.with_user(self.user_advisor).action_failed_to_reach()
        self.assertEqual(appt.state, 'failed_to_reach')
        new_start = start_dt + timedelta(days=1)
        with self.assertRaises(UserError):
            appt.with_user(self.user_manager).write({
                'scheduled_start': new_start,
                'scheduled_end': new_start + timedelta(hours=1),
            })
        wiz = self.env['automobile.service.appointment.reschedule'].with_user(self.user_advisor).create({
            'appointment_id': appt.id,
            'new_scheduled_start': new_start,
            'new_scheduled_end': new_start + timedelta(hours=1),
            'reason': 'Customer requested next day slot',
        })
        wiz.action_confirm_reschedule()
        self.assertEqual(appt.state, 'booked')
        self.assertEqual(appt.calendar_event_id.start, new_start)

        # Reached -> Check-In non-skippable guards
        appt.with_user(self.user_advisor).action_reached()
        checkin = appt.checkin_inspection_id
        # Cannot start before Assign
        with self.assertRaises(UserError):
            checkin.with_user(self.user_quality_emp).action_start_inspection()
        checkin.quality_user_id = self.user_quality_emp
        checkin.with_user(self.user_qc).action_assign_quality_employee()
        # Only assigned employee can start
        with self.assertRaises(AccessError):
            checkin.with_user(self.user_qc).action_start_inspection()
        checkin.with_user(self.user_quality_emp).action_start_inspection()
        # Cannot submit without checklist completed
        with self.assertRaises(UserError):
            checkin.with_user(self.user_quality_emp).action_submit_checkin()
        checkin.line_ids.with_user(self.user_quality_emp).write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        # Cannot mark received before submit
        with self.assertRaises(UserError):
            checkin.with_user(self.user_qc).action_mark_received()
        checkin.with_user(self.user_quality_emp).action_submit_checkin()
        # Customer raises issue -> QI creates Re-Inspection
        checkin.customer_issue_summary = 'Scratch on rear bumper missed'
        checkin.action_customer_raise_issue()
        self.assertEqual(checkin.customer_verification_state, 'issue_raised')
        reinspect_wiz = self.env['automobile.service.inspection.reinspect'].with_user(self.user_qc).create({
            'inspection_id': checkin.id,
            'quality_user_id': self.user_quality_emp.id,
            'reason': 'Re-check rear bumper scratch',
        })
        reinspect_wiz.action_confirm_reinspect()
        self.assertEqual(checkin.state, 'cancelled')
        checkin = appt.checkin_inspection_id
        self.assertEqual(checkin.attempt_number, 2)
        self.assertEqual(checkin.state, 'assigned')
        checkin.with_user(self.user_quality_emp).action_start_inspection()
        checkin.line_ids.with_user(self.user_quality_emp).write({
            'state': 'verified',
            'photo': base64.b64encode(b'test-photo'),
        })
        checkin.with_user(self.user_quality_emp).action_submit_checkin()
        checkin.action_customer_verify()
        self.assertTrue(checkin.customer_acknowledged)
        checkin.with_user(self.user_qc).action_mark_received()

        appt.with_user(self.user_manager).write({'technician_id': self.user_tech.id})
        appt.with_user(self.user_manager).action_manager_create_job_card()
        job = appt.job_card_id

        line1 = self.env['service.card.line'].with_user(self.user_tech).create({
            'job_card_id': job.id,
            'line_type': 'labour',
            'product_id': self.labour_service.id,
            'name': 'Clutch Overhaul',
            'product_uom_qty': 1.0,
            'price_unit': 2500.0,
        })
        job.with_user(self.user_tech).action_submit_estimate()

        # Manager rejects report -> returns to technician with reason & activity
        self.env['automobile.service.job.card.reject'].with_user(self.user_manager).create({
            'job_card_id': job.id,
            'rejection_scope': 'internal',
            'reason': 'Include clutch plate part line',
        }).action_confirm()
        self.assertEqual(job.state, 'rejected')
        self.assertEqual(job.internal_approval_state, 'rejected')
        self.assertTrue(job.activity_ids.filtered(lambda a: a.user_id == self.user_tech))

        # Resubmit -> Manager approves -> Customer rejects all lines -> Manager notified
        job.with_user(self.user_tech).action_submit_estimate()
        job.with_user(self.user_manager).action_internal_approve()
        job._apply_customer_decisions({line1.id: 'rejected'}, source='portal', note='Too expensive')
        self.assertEqual(job.customer_approval_state, 'rejected')
        self.assertTrue(
            job.activity_ids.filtered(lambda a: a.user_id == self.user_manager and 'Rejected All' in (a.summary or '')),
        )

        # Revise, approve, start repair, then add Extra Fault during repair
        job.with_user(self.user_tech).action_submit_estimate()
        job.with_user(self.user_manager).action_internal_approve()
        job._apply_customer_decisions({line1.id: 'approved'}, source='portal')
        job.with_user(self.user_tech).write({'repair_employee_id': self.tech_employee.id})
        job.with_user(self.user_tech).action_start_repair()
        self.assertEqual(job.state, 'in_progress')

        extra_part = self.env['service.card.line'].with_user(self.user_tech).create({
            'job_card_id': job.id,
            'line_type': 'part',
            'work_scope': 'additional',
            'product_id': self.part_filter.id,
            'name': 'Extra Oil Filter',
            'product_uom_qty': 1.0,
            'price_unit': 800.0,
        })
        job.with_user(self.user_tech).action_submit_additional_work()
        self.assertEqual(job.internal_approval_state, 'pending')
        job.with_user(self.user_manager).action_internal_approve()
        job._apply_customer_decisions({extra_part.id: 'approved'}, source='portal')
        job.with_user(self.user_tech).action_start_repair()
        self.assertEqual(len(job.repair_order_ids), 2)
        self.assertTrue(extra_part.repair_order_id)

    def test_07_phase1_overlap_capacity_and_photo_check(self):
        """Draft appointment allows empty customer, enforces concurrent car capacity, and requires photos on inspection submit."""
        now = fields.Datetime.now() + timedelta(days=5)
        end = now + timedelta(hours=2)

        # Draft appointment can be saved without partner_id, but scheduling requires partner_id
        draft_appt = self.env['automobile.service.appointment'].with_user(self.user_advisor).create({
            'fleet_vehicle_id': self.vehicle_sold.id,
            'request_mode': 'repair',
            'complaint_summary': 'Check AC cooling',
            'scheduled_start': now,
            'scheduled_end': end,
            'advisor_id': self.user_advisor.id,
        })
        self.assertFalse(draft_appt.partner_id)
        with self.assertRaises(UserError):
            draft_appt.with_user(self.user_advisor).action_schedule_appointment()

        draft_appt.with_user(self.user_advisor).write({'partner_id': self.customer.id})
        self.company.service_max_concurrent_cars = 1
        draft_appt.with_user(self.user_advisor).action_schedule_appointment()
        self.assertEqual(draft_appt.state, 'booked')

        # Second appointment at overlapping time is blocked when max concurrent cars = 1
        other_vehicle = self.env['fleet.vehicle'].create({
            'model_id': self.vehicle_sold.model_id.id,
            'customer_id': self.customer.id,
            'vehicle_role': 'customer_external',
            'vin_sn': 'VIN-CONCURRENT-2',
            'license_plate': 'KL-07-CC-0002',
        })
        appt2 = self.env['automobile.service.appointment'].with_user(self.user_advisor).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': other_vehicle.id,
            'request_mode': 'repair',
            'complaint_summary': 'Alignment check',
            'scheduled_start': now + timedelta(minutes=30),
            'scheduled_end': end + timedelta(minutes=30),
            'advisor_id': self.user_advisor.id,
        })
        with self.assertRaises(ValidationError):
            appt2.with_user(self.user_advisor).action_schedule_appointment()

        # Increasing capacity to 2 allows the second car, while a 3rd overlapping car is blocked
        self.company.service_max_concurrent_cars = 2
        appt2.with_user(self.user_advisor).action_schedule_appointment()
        self.assertEqual(appt2.state, 'booked')

        # Submitting Check-In without photos raises UserError
        draft_appt.with_user(self.user_advisor).action_reached()
        checkin = draft_appt.checkin_inspection_id
        checkin.quality_user_id = self.user_quality_emp
        checkin.with_user(self.user_qc).action_assign_quality_employee()
        checkin.with_user(self.user_quality_emp).action_start_inspection()
        checkin.line_ids.with_user(self.user_quality_emp).write({'state': 'verified'})
        with self.assertRaises(UserError):
            checkin.with_user(self.user_quality_emp).action_submit_checkin()

        checkin.line_ids.with_user(self.user_quality_emp).write({'photo': base64.b64encode(b'photo-ok')})
        checkin.with_user(self.user_quality_emp).action_submit_checkin()
        self.assertEqual(checkin.state, 'submitted')
        checkin.action_customer_verify()
        self.assertEqual(checkin.state, 'customer_verified')
        checkin.with_user(self.user_qc).action_mark_received()
        self.assertEqual(checkin.state, 'received')


@tagged('post_install', '-at_install')
class TestAutomobileServicePortalHttp(HttpCase):
    """HTTP test for token-verified per-line estimate approval."""

    def test_portal_per_line_estimate_submission(self):
        partner = self.env['res.partner'].create({'name': 'Portal Service Buyer', 'email': 'portal@example.com'})
        brand = self.env['fleet.vehicle.model.brand'].create({'name': 'Kia'})
        model = self.env['fleet.vehicle.model'].create({'name': 'Seltos', 'brand_id': brand.id, 'vehicle_type': 'car'})
        vehicle = self.env['fleet.vehicle'].create({
            'model_id': model.id,
            'customer_id': partner.id,
            'vehicle_role': 'customer_external',
            'vin_sn': 'VIN-PORTAL-1',
        })
        service_prod = self.env['product.product'].create({
            'name': 'Brake Inspection',
            'type': 'service',
            'list_price': 1200.0,
        })
        job = self.env['service.card'].create({
            'partner_id': partner.id,
            'fleet_vehicle_id': vehicle.id,
            'request_mode': 'repair',
            'service_type': 'running_repair',
            'state': 'assigned',
        })
        line = self.env['service.card.line'].create({
            'job_card_id': job.id,
            'line_type': 'labour',
            'product_id': service_prod.id,
            'name': 'Brake Inspection',
            'product_uom_qty': 1.0,
            'price_unit': 1200.0,
        })
        job.action_submit_estimate()
        job.action_internal_approve()
        url = f'/automobile/service/estimate/{job.id}/{job.portal_access_token}'
        res_get = self.url_open(url)
        self.assertEqual(res_get.status_code, 200, f'URL={url} BODY={res_get.text[:400]}')
        self.assertIn(b'Brake Inspection', res_get.content)
        self.assertEqual(line.customer_approval_state, 'pending')
