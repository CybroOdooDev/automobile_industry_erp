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

_INSURANCE_COVERAGE_KEYS = frozenset(key for key, _label in INSURANCE_COVERAGE_SELECTION)


class AutomobileInsuranceCoverageType(models.Model):
    """Configurable Vehicle Insurance Coverage Type model."""

    _name = 'automobile.insurance.coverage.type'
    _description = 'Insurance Coverage Type'
    _order = 'sequence, name'

    name = fields.Char(string='Coverage Type', required=True, translate=True, help='Display name of the insurance coverage type.')
    code = fields.Char(string='Code', help='Optional technical code for this coverage type.')
    sequence = fields.Integer(default=10, help='Display order.')
    description = fields.Text(string='Description', help='Optional details about what this coverage type includes.')
    active = fields.Boolean(default=True, help='Indicates whether this coverage type is active.')

    def _load_records_create(self, vals_list):
        """Reuse existing coverage type records if a matching code or name already exists in DB."""
        res_ids = []
        CoverageType = self.sudo().with_context(active_test=False)
        for vals in vals_list:
            existing = CoverageType
            code = vals.get('code')
            name = vals.get('name')
            if code:
                existing = CoverageType.search([('code', '=', code)], limit=1)
            if not existing and name:
                existing = CoverageType.search([('name', '=', name)], limit=1)
                if not existing and self.env.lang != 'en_US':
                    existing = CoverageType.with_context(lang='en_US').search([('name', '=', name)], limit=1)
            if existing:
                existing.write(vals)
                res_ids.append(existing.id)
            else:
                created = super(AutomobileInsuranceCoverageType, self)._load_records_create([vals])
                res_ids.append(created.id)
        return self.browse(res_ids)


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
    policy_count = fields.Integer(
        string='Insurance Policies',
        compute='_compute_policy_count',
        help='Number of Insurance Policies using this Vehicle Insurance partner or its plans.',
    )

    def _compute_policy_count(self):
        """Count all Insurance Policies referencing this Vehicle Insurance partner or its plan lines."""
        Policy = self.env['automobile.insurance.policy'].sudo()
        for rec in self:
            if not rec.id:
                rec.policy_count = 0
                continue
            rec.policy_count = Policy.search_count([
                '|',
                ('insurance_id', '=', rec.id),
                ('insurance_line_id.insurance_id', '=', rec.id),
            ])

    def action_view_insurance_policies(self):
        """Open all Insurance Policies using this Vehicle Insurance partner or its plans."""
        self.ensure_one()
        domain = [
            '|',
            ('insurance_id', '=', self.id),
            ('insurance_line_id.insurance_id', '=', self.id),
        ]
        action = {
            'name': _('Insurance Policies'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.insurance.policy',
            'view_mode': 'list,form',
            'domain': domain,
            'context': {'create': False},
        }
        policies = self.env['automobile.insurance.policy'].search(domain)
        if len(policies) == 1:
            action.update({
                'view_mode': 'form',
                'res_id': policies.id,
            })
        return action

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used_in_policy(self):
        """Prevent deleting a Vehicle Insurance partner/plan record if it is used in any Insurance Policy."""
        Policy = self.env['automobile.insurance.policy'].sudo()
        for rec in self:
            policies = Policy.search([
                '|',
                ('insurance_id', '=', rec.id),
                ('insurance_line_id.insurance_id', '=', rec.id),
            ], limit=5)
            if policies:
                raise UserError(_(
                    'Cannot delete Vehicle Insurance "%s" because it is used in Insurance Policy. '
                    'Please archive it instead.',
                    rec.display_name,

                ))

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
    coverage_type_id = fields.Many2one(
        'automobile.insurance.coverage.type',
        string='Coverage Type',
        help='Insurance coverage type configured under Insurance Coverage Types.',
    )
    insurance_type = fields.Selection(
        selection=INSURANCE_COVERAGE_SELECTION,
        string='Coverage Type (Legacy)',
        required=False,
        default='bumper_to_bumper',
        help='Legacy selection key synchronized with Coverage Type.',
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

    @api.model
    def _resolve_coverage_type_for_code(self, code):
        """Find the automobile.insurance.coverage.type record matching a legacy selection key."""
        if not code:
            return self.env['automobile.insurance.coverage.type']
        return self.env['automobile.insurance.coverage.type'].sudo().with_context(active_test=False).search(
            [('code', '=', code)], limit=1
        )

    @api.model
    def _backfill_coverage_types(self):
        """Backfill coverage_type_id on existing insurance plan lines from legacy insurance_type."""
        lines = self.sudo().with_context(active_test=False).search([
            ('coverage_type_id', '=', False),
            ('insurance_type', '!=', False),
        ])
        for line in lines:
            cov = self._resolve_coverage_type_for_code(line.insurance_type)
            if cov:
                line.write({'coverage_type_id': cov.id})
        return True

    @api.onchange('coverage_type_id')
    def _onchange_coverage_type_id(self):
        """Sync legacy insurance_type selection key from selected Coverage Type."""
        for line in self:
            if line.coverage_type_id and line.coverage_type_id.code in _INSURANCE_COVERAGE_KEYS:
                line.insurance_type = line.coverage_type_id.code
            elif line.coverage_type_id:
                line.insurance_type = False

    @api.model_create_multi
    def create(self, vals_list):
        """Sync coverage_type_id and insurance_type automatically on creation."""
        CoverageType = self.env['automobile.insurance.coverage.type'].sudo()
        cleaned = []
        for vals in vals_list:
            vals = dict(vals)
            if vals.get('coverage_type_id') and 'insurance_type' not in vals:
                cov = CoverageType.browse(vals['coverage_type_id'])
                vals['insurance_type'] = cov.code if cov.exists() and cov.code in _INSURANCE_COVERAGE_KEYS else False
            elif not vals.get('coverage_type_id'):
                code = vals.get('insurance_type') or 'bumper_to_bumper'
                cov = self._resolve_coverage_type_for_code(code)
                if cov:
                    vals['coverage_type_id'] = cov.id
            cleaned.append(vals)
        return super().create(cleaned)

    def write(self, vals):
        """Keep coverage_type_id and insurance_type synchronized on write."""
        vals = dict(vals)
        if 'coverage_type_id' in vals and 'insurance_type' not in vals:
            cov = (
                self.env['automobile.insurance.coverage.type'].sudo().browse(vals['coverage_type_id'])
                if vals.get('coverage_type_id')
                else self.env['automobile.insurance.coverage.type']
            )
            vals['insurance_type'] = cov.code if cov.exists() and cov.code in _INSURANCE_COVERAGE_KEYS else False
        elif 'insurance_type' in vals and 'coverage_type_id' not in vals:
            cov = self._resolve_coverage_type_for_code(vals.get('insurance_type'))
            if cov:
                vals['coverage_type_id'] = cov.id
        return super().write(vals)

    @api.depends('insurance_company_id.name', 'coverage_type_id.name', 'insurance_type', 'rate_pct', 'min_years')
    def _compute_name(self):
        """Compute name."""
        cov_labels = dict(self._fields['insurance_type']._description_selection(self.env))
        for line in self:
            company = line.insurance_company_id.name or _('Insurance')
            cov = line.coverage_type_id.name or cov_labels.get(line.insurance_type, line.insurance_type or '')
            yrs = line.min_years or '1'
            line.name = f'{company} - {cov} ({line.rate_pct:g}% | Min {yrs} Yr)'

    @api.constrains('rate_pct')
    def _check_rate_pct(self):
        """Validate constraints on rate pct."""
        for line in self:
            if line.rate_pct < 0.0 or line.rate_pct > 100.0:
                raise ValidationError(_('Insurance Rate (%) must be between 0 and 100.'))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used_in_policy(self):
        """Prevent deleting an Insurance Plan line if it is used in any Insurance Policy."""
        Policy = self.env['automobile.insurance.policy'].sudo()
        for line in self:
            policies = Policy.search([('insurance_line_id', '=', line.id)], limit=5)
            if policies:
                names = ', '.join(policies.mapped('name'))
                raise UserError(_(
                    'Cannot delete Insurance Plan "%s" because it is used in Insurance Policy record(s): %s. '
                    'Please archive it instead.',
                    line.display_name,
                    names,
                ))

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
