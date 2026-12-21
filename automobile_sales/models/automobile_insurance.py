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
    """Vehicle Insurance Partner & Plans model."""

    _name = 'automobile.vehicle.insurance'
    _description = 'Vehicle Insurance Partner & Plans'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name, id'

    name = fields.Char(
        string='Insurance Reference',
        compute='_compute_name',
        precompute=True,
        store=True,
        required=True,
        tracking=True,
        help='Insurance Reference for this record.',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
        help='Company linked to this record.',
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        string='Insurance Company',
        required=True,
        tracking=True,
        help='Partner marked as an Insurance Company providing these plans.',
    )
    agent_id = fields.Many2one(
        'res.partner',
        string='Agent',
        tracking=True,
        help='Agent contact belonging to the selected Insurance Company.',
    )
    agent_name = fields.Char(
        related='agent_id.name',
        string='Agent Name',
        help='Display name of the assigned insurance agent.',
    )
    branch_id = fields.Many2one(
        'res.partner',
        string='Branch Address',
        domain="[('parent_id', '=?', insurance_company_id), ('type', '=', 'branch')]",
        tracking=True,
        help='Branch address contact belonging to the selected Insurance Company.',
    )
    branch_location = fields.Char(
        string='Branch Location',
        tracking=True,
        help='Branch Location for this record.',
    )
    branch_address = fields.Char(
        string='Formatted Branch Address',
        compute='_compute_branch_address',
        store=True,
        help='Branch address resolved from the selected Branch contact or Branch Location.',
    )
    partnership_rate = fields.Float(
        string='Partnership Rate (%)',
        default=0.0,
        tracking=True,
        help='Dealership partnership percentage with this insurance provider.',
    )
    active = fields.Boolean(default=True, help='Indicates whether active is enabled or active.')
    line_ids = fields.One2many(
        'automobile.vehicle.insurance.line',
        'insurance_id',
        string='Insurance Plans',
        help='Related insurance plans associated with this record.',
    )

    @api.onchange('insurance_company_id')
    def _onchange_insurance_company_id(self):
        """Reset agent and branch when they do not belong to the chosen insurance company."""
        for rec in self:
            if rec.agent_id and rec.insurance_company_id and rec.agent_id.parent_id != rec.insurance_company_id:
                rec.agent_id = False
            if rec.branch_id and rec.insurance_company_id and rec.branch_id.parent_id != rec.insurance_company_id:
                rec.branch_id = False

    @api.onchange('branch_id')
    def _onchange_branch_id(self):
        """Fill Branch Location from the chosen Branch Address contact when empty."""
        for rec in self:
            if rec.branch_id and not rec.branch_location:
                rec.branch_location = rec.branch_id.city or rec.branch_id.name or False

    @api.depends('branch_id', 'branch_id.contact_address_inline', 'branch_id.city', 'branch_location')
    def _compute_branch_address(self):
        """Compute branch address from the linked branch contact or branch location text."""
        for rec in self:
            rec.branch_address = (
                (rec.branch_id.contact_address_inline if rec.branch_id else False)
                or rec.branch_location
                or False
            )

    @api.depends('insurance_company_id.name', 'branch_location')
    def _compute_name(self):
        """Compute name."""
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
        """Validate constraints on partnership rate."""
        for rec in self:
            if rec.partnership_rate < 0.0 or rec.partnership_rate > 100.0:
                raise ValidationError(_('Partnership Rate (%) must be between 0 and 100.'))


class AutomobileVehicleInsuranceLine(models.Model):
    """Vehicle Insurance Plan Line model."""

    _name = 'automobile.vehicle.insurance.line'
    _description = 'Vehicle Insurance Plan Line'
    _order = 'insurance_company_id, insurance_type, min_years, id'

    insurance_id = fields.Many2one(
        'automobile.vehicle.insurance',
        string='Insurance Partner',
        required=True,
        ondelete='cascade',
        index=True,
        help='Insurance Partner linked to this record.',
    )
    company_id = fields.Many2one(
        'res.company',
        related='insurance_id.company_id',
        store=True,
        readonly=True,
        help='Company referenced from insurance_id.company_id.',
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        related='insurance_id.insurance_company_id',
        string='Insurance Company',
        store=True,
        readonly=True,
        help='Insurance Company referenced from insurance_id.insurance_company_id.',
    )
    agent_id = fields.Many2one(
        'res.partner',
        related='insurance_id.agent_id',
        string='Agent',
        store=True,
        readonly=True,
        help='Agent referenced from insurance_id.agent_id.',
    )
    branch_location = fields.Char(
        related='insurance_id.branch_location',
        string='Branch Location',
        store=True,
        readonly=True,
        help='Branch Location referenced from insurance_id.branch_location.',
    )
    partnership_rate = fields.Float(
        related='insurance_id.partnership_rate',
        string='Partnership Rate (%)',
        store=True,
        readonly=True,
        help='Partnership Rate (%) referenced from insurance_id.partnership_rate.',
    )
    name = fields.Char(
        string='Policy Name',
        compute='_compute_name',
        store=True,
        readonly=False,
        help='Policy Name for this record.',
    )
    vehicle_type_id = fields.Many2one(
        'fleet.vehicle.type',
        string='Vehicle Type',
        required=True,
        help='Vehicle Type linked to this record.',
    )
    insurance_type = fields.Selection(
        selection=INSURANCE_COVERAGE_SELECTION,
        string='Coverage Type',
        required=True,
        default='bumper_to_bumper',
        help='Current selection for coverage type.',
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
        help='Insurance Rate (%) value recorded for this record.',
    )
    active = fields.Boolean(default=True, help='Indicates whether active is enabled or active.')

    @api.depends('insurance_company_id.name', 'insurance_type', 'rate_pct', 'min_years')
    def _compute_name(self):
        """Compute name."""
        cov_labels = dict(self._fields['insurance_type']._description_selection(self.env))
        for line in self:
            company = line.insurance_company_id.name or _('Insurance')
            cov = cov_labels.get(line.insurance_type, line.insurance_type or '')
            yrs = line.min_years or '1'
            line.name = f'{company} - {cov} ({line.rate_pct:g}% | Min {yrs} Yr)'

    @api.constrains('rate_pct')
    def _check_rate_pct(self):
        """Validate constraints on rate pct."""
        for line in self:
            if line.rate_pct < 0.0 or line.rate_pct > 100.0:
                raise ValidationError(_('Insurance Rate (%) must be between 0 and 100.'))

    def action_select_for_job_card(self):
        """Execute workflow action: select for job card."""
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
