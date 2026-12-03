# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


RTO_ID_PROOF_TYPES = [
    ('aadhaar', 'Aadhaar Card'),
    ('pan', 'PAN Card'),
    ('driving_license', 'Driving License'),
    ('passport', 'Passport'),
    ('voter_id', 'Voter ID'),
    ('other', 'Other Government ID'),
]


class ResPartner(models.Model):
    _inherit = 'res.partner'

    rto_id_proof_type = fields.Selection(
        selection=RTO_ID_PROOF_TYPES,
        string='RTO ID Proof Type',
        tracking=True,
    )
    rto_id_proof_number = fields.Char(
        string='RTO ID Proof Number',
        tracking=True,
    )
