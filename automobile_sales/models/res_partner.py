# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class ResPartner(models.Model):
    """Extend Partner with an insurance company flag and Branch Address contact type."""

    _inherit = 'res.partner'

    _complete_name_displayed_types = ('invoice', 'delivery', 'other', 'branch')

    type = fields.Selection(
        selection_add=[('branch', 'Branch Address')],
        help='Address type for related contacts, including dealership or insurer Branch Addresses.',
    )
    is_insurance_company = fields.Boolean(
        string='Is Insurance Company',
        tracking=True,
        help='Enable this option to mark this contact as an automobile insurance company.',
    )

    @api.depends('parent_id', 'type')
    def _compute_type_address_label(self):
        """Display Branch Address label for branch-type child contacts."""
        super()._compute_type_address_label()
        for partner in self.filtered(lambda p: p.type == 'branch'):
            partner.type_address_label = _('Branch Address')

    def _avatar_get_placeholder_path(self):
        """Return placeholder image path for Branch Address contacts."""
        if self.type == 'branch':
            return 'base/static/img/avatar_placeholder_other.png'
        return super()._avatar_get_placeholder_path()
