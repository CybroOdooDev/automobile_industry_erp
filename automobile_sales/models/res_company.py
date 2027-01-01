# -*- coding: utf-8 -*-

import re

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools import formataddr

SERVICE_PRODUCT_DEFS = {
    'road_tax': ('automobile_road_tax_product_id', 'automobile_sales.prod_service_road_tax', 'AUTO-ROAD-TAX', 'Road Tax (Statutory Service Fee)', 45000.0),
    'insurance': ('automobile_insurance_product_id', 'automobile_sales.prod_service_insurance', 'AUTO-INSURANCE', 'Comprehensive Vehicle Insurance', 35000.0),
    'rto_charge': ('automobile_rto_charge_product_id', 'automobile_sales.prod_service_rto_fee', 'AUTO-RTO-FEE', 'RTO Registration Service Fee', 12000.0),
    'fancy_number': ('automobile_fancy_number_product_id', 'automobile_sales.prod_service_fancy_number', 'AUTO-FANCY-NO', 'Fancy / Choice Number Fee', 0.0),
    'hsrp_plate': ('automobile_hsrp_charge_product_id', 'automobile_sales.prod_service_hsrp_charge', 'AUTO-HSRP-CHARGE', 'HSRP License Plate Charges', 1000.0),
    'trade_in': ('automobile_trade_in_product_id', 'automobile_sales.prod_service_trade_in', 'AUTO-TRADE-IN', 'Used Vehicle Trade-In Deduction', 0.0),
    'test_drive_extra_km': ('automobile_test_drive_charge_product_id', 'automobile_sales.prod_service_test_drive_extra_km', 'AUTO-TD-EXTRA-KM', 'Test Drive Extra KM Charge', 0.0),
}


class ResCompany(models.Model):
    """Automobile dealership extensions for res.company."""

    _inherit = 'res.company'

    test_drive_km_limit = fields.Float(
        string='Default Test Drive KM Limit',
        default=15.0,
        help='Default maximum distance allowed per test drive appointment.',
    )
    automobile_road_tax_product_id = fields.Many2one(
        'product.product',
        string='Road Tax Service Product',
        domain="[('type', '=', 'service')]",
        default=lambda self: self.env.ref('automobile_sales.prod_service_road_tax', raise_if_not_found=False),
        help='Default service product used for the Road Tax line on automobile Quotations.',
    )
    automobile_insurance_product_id = fields.Many2one(
        'product.product',
        string='Vehicle Insurance Service Product',
        domain="[('type', '=', 'service')]",
        default=lambda self: self.env.ref('automobile_sales.prod_service_insurance', raise_if_not_found=False),
        help='Default service product used for the Vehicle Insurance line on automobile Quotations.',
    )
    automobile_rto_charge_product_id = fields.Many2one(
        'product.product',
        string='RTO Registration Service Product',
        domain="[('type', '=', 'service')]",
        default=lambda self: self.env.ref('automobile_sales.prod_service_rto_fee', raise_if_not_found=False),
        help='Default service product used for the RTO Registration Fee line on automobile Quotations.',
    )
    automobile_rto_registration_fee = fields.Monetary(
        string='Default RTO Registration Fee',
        currency_field='currency_id',
        default=12000.0,
        help='Default RTO registration fee applied automatically on automobile Quotations and RTO Registrations.',
    )
    automobile_fancy_number_product_id = fields.Many2one(
        'product.product',
        string='Fancy Number Fee Product',
        domain="[('type', '=', 'service')]",
        default=lambda self: self.env.ref('automobile_sales.prod_service_fancy_number', raise_if_not_found=False),
        help='Default service product used when billing a dealership-paid Fancy Number Fee on a Quotation.',
    )
    automobile_hsrp_charge_product_id = fields.Many2one(
        'product.product',
        string='HSRP License Plate Charge Product',
        domain="[('type', '=', 'service')]",
        default=lambda self: self.env.ref('automobile_sales.prod_service_hsrp_charge', raise_if_not_found=False),
        help='Default service product used for HSRP license plate charges on automobile Quotations.',
    )
    automobile_trade_in_product_id = fields.Many2one(
        'product.product',
        string='Trade-In Deduction Product',
        domain="[('type', '=', 'service')]",
        default=lambda self: self.env.ref('automobile_sales.prod_service_trade_in', raise_if_not_found=False),
        help='Default service product used to add the negative Trade-In deduction line on a Quotation.',
    )
    automobile_test_drive_charge_product_id = fields.Many2one(
        'product.product',
        string='Test Drive Extra KM Charge Product',
        domain="[('type', '=', 'service')]",
        default=lambda self: self.env.ref('automobile_sales.prod_service_test_drive_extra_km', raise_if_not_found=False),
        help='Service product used when billing Test Drive Extra KM Charges on a Quotation.',
    )
    automobile_hsrp_vendor_id = fields.Many2one(
        'res.partner',
        string='Default HSRP Vendor',
        help='Default vendor used to auto-create and confirm an HSRP Purchase Order when an RTO Registration is marked Registered.',
    )
    automobile_hsrp_product_id = fields.Many2one(
        'product.product',
        string='HSRP License Plate Product',
        domain="[('purchase_ok', '=', True)]",
        default=lambda self: self.env.ref('automobile_sales.prod_hsrp_license_plate', raise_if_not_found=False),
        help='Default purchase product used on automatically created HSRP Purchase Orders.',
    )

    @api.constrains('automobile_rto_registration_fee')
    def _check_automobile_rto_registration_fee(self):
        for company in self:
            if company.automobile_rto_registration_fee < 0:
                raise ValidationError(_('Default RTO Registration Fee cannot be negative.'))

    def _get_automobile_service_product(self, key, create_if_missing=True):
        """Return default statutory/trade-in service product without requiring Settings config."""
        self.ensure_one()
        field_name, xmlid, code, name, list_price = SERVICE_PRODUCT_DEFS[key]
        product = self[field_name]
        if product:
            return product
        product = self.env.ref(xmlid, raise_if_not_found=False)
        if not product:
            product = self.env['product.product'].sudo().search([
                '&', ('type', '=', 'service'),
                '|', ('default_code', '=', code), ('name', '=', name),
            ], limit=1)
        if not product and create_if_missing:
            product = self.env['product.product'].sudo().create({
                'name': name,
                'default_code': code,
                'type': 'service',
                'list_price': list_price,
                'sale_ok': True,
                'purchase_ok': False,
                'company_id': False,
            })
        return product or self.env['product.product']

    def _get_automobile_hsrp_product(self):
        """Return configured HSRP plate product, or auto-create a non-storable consumable so PO generates a receipt without polluting stock."""
        self.ensure_one()
        if self.automobile_hsrp_product_id:
            return self.automobile_hsrp_product_id
        product = self.env.ref('automobile_sales.prod_hsrp_license_plate', raise_if_not_found=False)
        if not product:
            Product = self.env['product.product'].sudo()
            product = Product.search([
                '|', ('default_code', '=', 'AUTO-HSRP-PLATE'),
                ('name', '=', 'HSRP License Plate Set'),
            ], limit=1)
        if not product:
            product = self.env['product.product'].sudo().create({
                'name': 'HSRP License Plate Set',
                'default_code': 'AUTO-HSRP-PLATE',
                'type': 'consu',
                'is_storable': False,
                'purchase_ok': True,
                'sale_ok': False,
                'standard_price': 1000.0,
                'company_id': False,
            })
        return product

    @staticmethod
    def _sanitize_email_header(value):
        """Internal helper to sanitize email header."""
        if not value or not isinstance(value, str):
            return value
        return re.sub(r'[\r\n]+', ' ', value).strip()

    def _get_automobile_email_from(self, sender_user=None):
        """Return a guaranteed non-empty RFC sender address for dealership emails."""
        self.ensure_one()
        company_name = self.name or 'Dealership'
        if self.email_formatted:
            return self._sanitize_email_header(self.email_formatted)
        if self.email:
            return self._sanitize_email_header(formataddr((company_name, self.email)))
        user = sender_user or self.env.user
        if user:
            if user.email_formatted:
                return self._sanitize_email_header(user.email_formatted)
            if user.email:
                return self._sanitize_email_header(formataddr((user.name or company_name, user.email)))
        alias_domain = self.alias_domain_id
        if alias_domain and getattr(alias_domain, 'default_from_email', False):
            return self._sanitize_email_header(formataddr((company_name, alias_domain.default_from_email)))
        mail_server = self.env['ir.mail_server'].sudo().search(
            [('smtp_user', 'ilike', '@')], order='sequence', limit=1,
        )
        if mail_server and mail_server.smtp_user:
            return self._sanitize_email_header(formataddr((company_name, mail_server.smtp_user)))
        return self._sanitize_email_header(formataddr((company_name, 'noreply@localhost.localdomain')))

    def _send_automobile_mail(
        self,
        template,
        res_id,
        recipient_partner=None,
        email_to=None,
        sender_user=None,
        force_send=False,
        extra_email_values=None,
    ):
        """Queue/send template mail with guaranteed email_from and explicit recipients."""
        self.ensure_one()
        if not template:
            return False
        email_values = {
            'email_from': self._get_automobile_email_from(sender_user=sender_user),
        }
        if email_to:
            email_values['email_to'] = self._sanitize_email_header(email_to)
            email_values['recipient_ids'] = [(5, 0, 0)]
        elif recipient_partner:
            email_values['recipient_ids'] = [(6, 0, [recipient_partner.id])]
            email_values['email_to'] = self._sanitize_email_header(recipient_partner.email) or False
        if extra_email_values:
            email_values.update(extra_email_values)
        for header_key in ('email_from', 'email_to', 'email_cc', 'reply_to', 'subject'):
            if email_values.get(header_key):
                email_values[header_key] = self._sanitize_email_header(email_values[header_key])
        return template.sudo().send_mail(res_id, force_send=force_send, email_values=email_values)
