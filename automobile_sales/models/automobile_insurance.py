# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

INSURANCE_DURATION_SELECTION = [
    ('1', '1 Year'),
    ('2', '2 Years'),
    ('3', '3 Years'),
    ('4', '4 Years'),
    ('5', '5 Years'),
]

INSURANCE_COVERAGE_SELECTION = [
    ('bumper_to_bumper', 'Bumper to Bumper'),
    ('comprehensive', 'Comprehensive'),
    ('third_party', 'Third Party'),
    ('zero_dep', 'Zero Depreciation'),
    ('own_damage', 'Own Damage'),
]


class AutomobileVehicleInsurance(models.Model):
    _name = 'automobile.vehicle.insurance'
    _description = 'Vehicle Insurance Partner & Plans'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name, id'

    name = fields.Char(
        string='Insurance Reference',
        compute='_compute_name',
        precompute=True,
        store=True,
        readonly=False,
        required=True,
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        string='Insurance Company',
        required=True,
        tracking=True,
    )
    agent_id = fields.Many2one(
        'res.partner',
        string='Agent',
        tracking=True,
    )
    branch_location = fields.Char(
        string='Branch Location',
        tracking=True,
    )
    partnership_rate = fields.Float(
        string='Partnership Rate (%)',
        default=0.0,
        tracking=True,
        help='Dealership partnership percentage with this insurance provider.',
    )
    active = fields.Boolean(default=True)
    line_ids = fields.One2many(
        'automobile.vehicle.insurance.line',
        'insurance_id',
        string='Insurance Plans',
    )

    @api.depends('insurance_company_id.name', 'branch_location')
    def _compute_name(self):
        for rec in self:
            company_name = rec.insurance_company_id.name or ''
            if company_name and rec.branch_location:
                rec.name = f'{company_name} ({rec.branch_location})'
            elif company_name:
                rec.name = company_name
            elif not rec.name:
                rec.name = _('New Insurance Partner')

    @api.constrains('partnership_rate')
    def _check_partnership_rate(self):
        for rec in self:
            if rec.partnership_rate < 0.0 or rec.partnership_rate > 100.0:
                raise ValidationError(_('Partnership Rate (%) must be between 0 and 100.'))


class AutomobileVehicleInsuranceLine(models.Model):
    _name = 'automobile.vehicle.insurance.line'
    _description = 'Vehicle Insurance Plan Line'
    _order = 'insurance_company_id, insurance_type, min_years, id'

    insurance_id = fields.Many2one(
        'automobile.vehicle.insurance',
        string='Insurance Partner',
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(
        'res.company',
        related='insurance_id.company_id',
        store=True,
        readonly=True,
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        related='insurance_id.insurance_company_id',
        string='Insurance Company',
        store=True,
        readonly=True,
    )
    agent_id = fields.Many2one(
        'res.partner',
        related='insurance_id.agent_id',
        string='Agent',
        store=True,
        readonly=True,
    )
    branch_location = fields.Char(
        related='insurance_id.branch_location',
        string='Branch Location',
        store=True,
        readonly=True,
    )
    partnership_rate = fields.Float(
        related='insurance_id.partnership_rate',
        string='Partnership Rate (%)',
        store=True,
        readonly=True,
    )
    name = fields.Char(
        string='Policy Name',
        compute='_compute_name',
        store=True,
        readonly=False,
    )
    vehicle_type_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Type',
        domain="[('is_vehicle_type', '=', True)]",
        required=True,
    )
    insurance_type = fields.Selection(
        selection=INSURANCE_COVERAGE_SELECTION,
        string='Coverage Type',
        required=True,
        default='bumper_to_bumper',
    )
    min_years = fields.Selection(
        selection=INSURANCE_DURATION_SELECTION,
        string='Base / Min Years',
        required=True,
        default='1',
        help='Minimum policy tenure required by this insurance plan.',
    )
    rate_pct = fields.Float(
        string='Insurance Rate (%)',
        required=True,
        default=0.0,
    )
    active = fields.Boolean(default=True)

    @api.depends('insurance_company_id.name', 'insurance_type', 'rate_pct', 'min_years')
    def _compute_name(self):
        cov_labels = dict(self._fields['insurance_type']._description_selection(self.env))
        for line in self:
            company = line.insurance_company_id.name or _('Insurance')
            cov = cov_labels.get(line.insurance_type, line.insurance_type or '')
            yrs = line.min_years or '1'
            line.name = f'{company} - {cov} ({line.rate_pct:g}% | Min {yrs} Yr)'

    @api.constrains('rate_pct')
    def _check_rate_pct(self):
        for line in self:
            if line.rate_pct < 0.0 or line.rate_pct > 100.0:
                raise ValidationError(_('Insurance Rate (%) must be between 0 and 100.'))

    def action_select_for_job_card(self):
        self.ensure_one()
        job_card_id = self.env.context.get('job_card_id')
        if not job_card_id:
            return False
        job_card = self.env['automobile.job.card'].browse(job_card_id)
        if not job_card.exists():
            return False
        if not job_card.is_editable:
            raise UserError(_('Job Card %s is not editable in its current state.', job_card.name))
        job_card.write({'insurance_line_id': self.id})
        return True
