# -*- coding: utf-8 -*-

from odoo import http
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal


class AutomobileServicePortal(CustomerPortal):
    """Extend standard Customer Portal with vehicle Service Job Card counters and list."""

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'service_job_card_count' in counters:
            partner = request.env.user.partner_id
            values['service_job_card_count'] = request.env['automobile.service.job.card'].sudo().search_count([
                ('partner_id', 'child_of', partner.commercial_partner_id.id),
            ])
        return values

    @http.route(['/my/service', '/my/service/page/<int:page>'], type='http', auth='user', website=True)
    def portal_my_service_job_cards(self, page=1, **kwargs):
        """Render the logged-in customer's vehicle Service Job Cards."""
        partner = request.env.user.partner_id
        JobCard = request.env['automobile.service.job.card'].sudo()
        domain = [('partner_id', 'child_of', partner.commercial_partner_id.id)]
        job_cards = JobCard.search(domain, order='id desc', limit=30, offset=(page - 1) * 30)
        return request.render('automobile_service.automobile_service_job_card_portal_list', {
            'job_cards': job_cards,
            'page_name': 'service_job_cards',
        })
