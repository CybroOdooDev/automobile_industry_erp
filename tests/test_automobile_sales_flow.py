# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestAutomobileSalesFlow(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_main = cls.env.company
        cls.company_main.partner_id.write({
            'partner_latitude': 10.0,
            'partner_longitude': 76.0,
        })
        cls.company_main.write({
            'stock_allocation_strategy': 'nearest',
            'discount_approval_limit': 5.0,
            'token_percentage': 10.0,
            'lead_followup_days': 2,
        })

        # Users & Groups
        cls.salesperson = cls.env['res.users'].create({
            'name': 'Auto Salesperson',
            'login': 'auto_salesperson',
            'email': 'salesperson@example.com',
            'company_id': cls.company_main.id,
            'company_ids': [Command.set([cls.company_main.id])],
            'group_ids': [Command.set([
                cls.env.ref('sales_team.group_sale_salesman').id,
                cls.env.ref('sale.group_discount_per_so_line').id,
            ])],
        })
        cls.sales_manager = cls.env['res.users'].create({
            'name': 'Auto Sales Manager',
            'login': 'auto_sales_manager',
            'email': 'manager@example.com',
            'company_id': cls.company_main.id,
            'company_ids': [Command.set([cls.company_main.id])],
            'group_ids': [Command.set([
                cls.env.ref('sales_team.group_sale_manager').id,
                cls.env.ref('sale.group_discount_per_so_line').id,
            ])],
        })
        cls.inspector = cls.env['res.users'].create({
            'name': 'Auto Trade-In Inspector',
            'login': 'auto_inspector',
            'email': 'inspector@example.com',
            'company_id': cls.company_main.id,
            'company_ids': [Command.set([cls.company_main.id])],
            'group_ids': [Command.set([
                cls.env.ref('automobile_sales.group_trade_in_inspector').id,
            ])],
        })
        cls.pdi_coordinator = cls.env['res.users'].create({
            'name': 'Auto PDI Coordinator',
            'login': 'auto_pdi_coord',
            'email': 'pdi@example.com',
            'company_id': cls.company_main.id,
            'company_ids': [Command.set([cls.company_main.id])],
            'group_ids': [Command.set([
                cls.env.ref('automobile_sales.group_pdi_rto_coordinator').id,
            ])],
        })
        cls.company_main.automobile_trade_in_inspector_id = cls.inspector.id

        # Customer
        cls.customer = cls.env['res.partner'].create({
            'name': 'John Motorist',
            'email': 'john.motorist@example.com',
            'phone': '+919999999999',
        })

        # Products: Vehicle, Statutory Charges, Accessories, Trade-In
        cls.vehicle_product = cls.env['product.product'].create({
            'name': 'Apex EV Sedan - Pearl White',
            'type': 'consu',
            'is_storable': True,
            'is_vehicle': True,
            'list_price': 1000000.0,
            'taxes_id': [Command.clear()],
        })
        cls.road_tax_product = cls.env['product.product'].create({
            'name': 'Road Tax',
            'type': 'service',
            'list_price': 50000.0,
            'taxes_id': [Command.clear()],
        })
        cls.insurance_product = cls.env['product.product'].create({
            'name': 'Comprehensive Insurance',
            'type': 'service',
            'list_price': 30000.0,
            'taxes_id': [Command.clear()],
        })
        cls.rto_product = cls.env['product.product'].create({
            'name': 'RTO Registration Charges',
            'type': 'service',
            'list_price': 10000.0,
            'taxes_id': [Command.clear()],
        })
        cls.trade_in_product = cls.env['product.product'].create({
            'name': 'Trade-In Credit',
            'type': 'service',
            'list_price': 0.0,
            'taxes_id': [Command.clear()],
        })
        cls.accessory_alloy = cls.env['product.product'].create({
            'name': 'Sport Alloy Wheels',
            'type': 'consu',
            'is_storable': True,
            'is_vehicle_accessory': True,
            'list_price': 25000.0,
            'taxes_id': [Command.clear()],
        })
        cls.company_main.write({
            'automobile_road_tax_product_id': cls.road_tax_product.id,
            'automobile_insurance_product_id': cls.insurance_product.id,
            'automobile_rto_charge_product_id': cls.rto_product.id,
            'automobile_trade_in_product_id': cls.trade_in_product.id,
        })

        # Raw part + BoM for MO fallback test
        cls.chassis_part = cls.env['product.product'].create({
            'name': 'EV Chassis Frame',
            'type': 'consu',
            'is_storable': True,
        })
        cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.vehicle_product.product_tmpl_id.id,
            'product_id': cls.vehicle_product.id,
            'product_qty': 1.0,
            'company_id': cls.company_main.id,
            'bom_line_ids': [Command.create({
                'product_id': cls.chassis_part.id,
                'product_qty': 1.0,
            })],
        })

        cls.warehouse_main = cls.env['stock.warehouse'].search([('company_id', '=', cls.company_main.id)], limit=1)

    def _put_stock(self, product, location, qty, in_date=None):
        quant = self.env['stock.quant'].sudo()._update_available_quantity(product, location, qty)
        if in_date:
            quants = self.env['stock.quant'].sudo().search([
                ('product_id', '=', product.id),
                ('location_id', '=', location.id),
            ])
            quants.write({'in_date': in_date})
        return quant

    def test_01_crm_stagnation_and_urgent_skipped_followup(self):
        test_drive_stage = self.env.ref('automobile_sales.crm_stage_test_drive')
        team = self.env['crm.team'].create({
            'name': 'EV Showroom Team',
            'user_id': self.sales_manager.id,
            'member_ids': [Command.set([self.salesperson.id])],
        })
        lead = self.env['crm.lead'].create({
            'name': 'Apex EV Inquiry',
            'type': 'opportunity',
            'partner_id': self.customer.id,
            'user_id': self.salesperson.id,
            'team_id': team.id,
            'stage_id': test_drive_stage.id,
            'vehicle_template_id': self.vehicle_product.product_tmpl_id.id,
            'vehicle_variant_id': self.vehicle_product.id,
            'has_customization': True,
            'customization_product_ids': [Command.set([self.accessory_alloy.id])],
        })
        stale_dt = fields.Datetime.now() - timedelta(days=5)
        self.env.cr.execute(
            "UPDATE crm_lead SET date_last_stage_update = %s WHERE id = %s",
            (stale_dt, lead.id),
        )
        lead.invalidate_recordset(['date_last_stage_update'])

        # First cron run schedules standard follow-up activity
        self.env['crm.lead']._cron_process_test_drive_stagnation()
        self.assertTrue(lead.stagnation_notified)
        self.assertEqual(len(lead.activity_ids), 1)
        self.assertEqual(lead.activity_ids.user_id, self.salesperson)

        # Simulate skipping/deleting the scheduled activity -> second cron run schedules urgent activity
        lead.activity_ids.unlink()
        self.env['crm.lead']._cron_process_test_drive_stagnation()
        self.assertTrue(lead.followup_escalated)
        self.assertEqual(len(lead.activity_ids), 1)
        self.assertIn('[URGENT]', lead.activity_ids.summary)
        self.assertEqual(lead.activity_ids.user_id, self.salesperson)

    def test_02_trade_in_todo_and_structured_so_with_rto_studio_token(self):
        # Put local stock for vehicle and accessory
        self._put_stock(self.vehicle_product, self.warehouse_main.lot_stock_id, 1.0)
        self._put_stock(self.accessory_alloy, self.warehouse_main.lot_stock_id, 2.0)

        # Create SO with structured lines + Trade-In + Discount >= limit
        order = self.env['sale.order'].with_user(self.salesperson).create({
            'partner_id': self.customer.id,
            'vehicle_product_id': self.vehicle_product.id,
            'has_customization': True,
            'customization_product_ids': [Command.set([self.accessory_alloy.id])],
            'has_trade_in': True,
            'trade_in_vehicle_info': '2020 Swift VXI',
            'token_percentage': 10.0,
        })

        # Verify structured lines: Vehicle + Road Tax + Insurance + RTO + Customization Section + Accessory
        self.assertTrue(order.is_automobile_order)
        self.assertEqual(order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle').price_unit, 1000000.0)
        self.assertTrue(order.order_line.filtered(lambda l: l.automobile_line_type == 'road_tax'))
        self.assertTrue(order.order_line.filtered(lambda l: l.automobile_line_type == 'insurance'))
        self.assertTrue(order.order_line.filtered(lambda l: l.automobile_line_type == 'rto_charge'))
        self.assertTrue(order.order_line.filtered(lambda l: l.display_type == 'line_section'))
        self.assertTrue(order.order_line.filtered(lambda l: l.automobile_line_type == 'customization'))

        # Verify Trade-In To-Do was auto-created for inspector
        self.assertTrue(order.trade_in_id)
        self.assertTrue(order.trade_in_id.task_id)
        self.assertFalse(order.trade_in_id.task_id.project_id)

        # Inspector uploads file, sets assessed value & submits via To-Do
        att = self.env['ir.attachment'].with_user(self.inspector).create({
            'name': 'rc_book.pdf',
            'raw': b'fake-pdf',
            'res_model': 'automobile.trade.in',
            'res_id': order.trade_in_id.id,
        })
        task = order.trade_in_id.task_id.with_user(self.inspector)
        task.write({
            'trade_in_assessed_value': 200000.0,
            'trade_in_attachment_ids': [Command.link(att.id)],
        })
        task.action_submit_trade_in_inspection()
        self.assertEqual(order.trade_in_status, 'inspected')

        order.trade_in_id.with_user(self.salesperson).action_apply_to_sale_order()
        self.assertTrue(order.order_line.filtered(lambda l: l.automobile_line_type == 'trade_in' and l.price_unit == -200000.0))

        # Apply 10% discount on vehicle line -> requires Studio Manager Approval
        vehicle_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle')
        vehicle_line.discount = 10.0
        self.assertTrue(order.requires_discount_approval)

        # Verify auto-configured Studio Approval Rule exists and blocks unapproved salesperson confirm
        studio_rule = self.env.ref('automobile_sales.studio_approval_rule_sale_discount')
        self.assertTrue(studio_rule.active)
        res_unapproved = order.with_user(self.salesperson).action_confirm()
        self.assertIsInstance(res_unapproved, dict)
        self.assertEqual(res_unapproved.get('tag'), 'display_notification')
        self.assertNotEqual(order.state, 'sale')

        # Manager approves the Studio rule on this SO
        studio_rule.with_user(self.sales_manager).set_approval(order.id, True)

        # Confirmation is still blocked until Customer RTO ID Proof Type & Number are filled
        with self.assertRaises(UserError):
            order.with_user(self.salesperson).action_confirm()

        # Fill Customer ID Proof Type & Number -> SO confirms & creates 10% of vehicle sale price Token Invoice
        order.with_user(self.salesperson).write({
            'rto_id_proof_type': 'aadhaar',
            'rto_id_proof_number': '1234-5678-9012',
        })
        order.with_user(self.salesperson).action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertTrue(order.token_invoiced)
        # Vehicle sale price after 10% discount = 900,000; 10% token = 90,000
        self.assertAlmostEqual(order.vehicle_sale_price, 900000.0)
        self.assertAlmostEqual(order.token_amount, 90000.0)
        self.assertEqual(len(order.invoice_ids), 1)
        self.assertAlmostEqual(order.invoice_ids[0].amount_total, 90000.0)

        # Because SO has customization, PDI email must be held and Helpdesk Ticket + Repair Order created
        self.assertEqual(order.customization_status, 'pending_fitting')
        self.assertFalse(order.pdi_email_sent)
        self.assertTrue(order.customization_ticket_id)
        self.assertEqual(len(order.customization_repair_ids), 1)
        repair = order.customization_repair_ids[0]
        self.assertEqual(repair.move_ids.mapped('product_id'), self.accessory_alloy)

        # Complete Repair Order -> releases PDI email gate automatically
        repair.action_validate()
        repair.move_ids.quantity = 1.0
        repair.action_repair_done()
        self.assertEqual(order.customization_status, 'done')
        self.assertTrue(order.pdi_ready_to_notify)
        self.assertTrue(order.pdi_email_sent)

        # Delivery gate blocks before PDI Passed & RTO Registered
        delivery = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        with self.assertRaises(UserError):
            delivery.with_user(self.pdi_coordinator).button_validate()

        order.with_user(self.pdi_coordinator).action_mark_pdi_passed()
        self.assertEqual(order.pdi_status, 'passed')

        with self.assertRaises(UserError):
            delivery.with_user(self.pdi_coordinator).button_validate()

        order.with_user(self.pdi_coordinator).write({
            'rto_office': 'KL-07 Ernakulam',
            'rto_reg_no': 'KL07AB1234',
        })
        order.with_user(self.pdi_coordinator).action_mark_rto_registered()
        self.assertEqual(order.rto_status, 'registered')

        delivery.with_user(self.pdi_coordinator).button_validate()
        self.assertEqual(delivery.state, 'done')

    def test_03_multicompany_nearest_vs_fifo_and_mo_fallback(self):
        # Create two sister showrooms: Near (10.1, 76.1) with newer stock, Far (28.6, 77.2) with older stock (FIFO)
        comp_near = self.env['res.company'].create({'name': 'Near Showroom'})
        comp_near.partner_id.write({'partner_latitude': 10.1, 'partner_longitude': 76.1})
        comp_far = self.env['res.company'].create({'name': 'Far Showroom'})
        comp_far.partner_id.write({'partner_latitude': 28.6, 'partner_longitude': 77.2})

        wh_near = self.env['stock.warehouse'].search([('company_id', '=', comp_near.id)], limit=1)
        wh_far = self.env['stock.warehouse'].search([('company_id', '=', comp_far.id)], limit=1)

        self._put_stock(
            self.vehicle_product,
            wh_near.lot_stock_id,
            1.0,
            in_date=fields.Datetime.now() - timedelta(days=1),
        )
        self._put_stock(
            self.vehicle_product,
            wh_far.lot_stock_id,
            1.0,
            in_date=fields.Datetime.now() - timedelta(days=10),
        )

        self.customer.write({'rto_id_proof_type': 'pan', 'rto_id_proof_number': 'ABCDE1234F'})

        # Case 1: Nearest Showroom strategy -> picks comp_near
        self.company_main.stock_allocation_strategy = 'nearest'
        so_near = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'vehicle_product_id': self.vehicle_product.id,
            'token_percentage': 0.0,
        })
        so_near.action_confirm()
        self.assertEqual(so_near.allocation_status, 'intercompany')
        self.assertEqual(so_near.intercompany_po_ids.partner_id, comp_near.partner_id)

        # Case 2: FIFO strategy -> picks comp_far (oldest in_date)
        self.company_main.stock_allocation_strategy = 'fifo'
        so_fifo = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'vehicle_product_id': self.vehicle_product.id,
            'token_percentage': 0.0,
        })
        so_fifo.action_confirm()
        self.assertEqual(so_fifo.allocation_status, 'intercompany')
        self.assertEqual(so_fifo.intercompany_po_ids.partner_id, comp_far.partner_id)

        # Case 3: Remove remaining stock from all showrooms -> triggers Manufacturing Order
        self.env['stock.quant'].sudo().search([('product_id', '=', self.vehicle_product.id)]).unlink()
        so_mo = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'vehicle_product_id': self.vehicle_product.id,
            'token_percentage': 0.0,
        })
        so_mo.action_confirm()
        self.assertEqual(so_mo.allocation_status, 'manufacturing')
        self.assertEqual(len(so_mo.automobile_mo_ids), 1)
        self.assertEqual(so_mo.automobile_mo_ids.product_id, self.vehicle_product)
