# -*- coding: utf-8 -*-

from odoo import models


class AutomobileKanbanFoldMixin(models.AbstractModel):
    """Mixin to keep Kanban state stages expanded with Cancelled folded."""

    _name = 'automobile.kanban.fold.mixin'
    _description = 'Kanban State Stage Fold Mixin'

    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        """Fold the Cancelled stage column while keeping active workflow stages expanded."""
        groups = super().formatted_read_group(
            domain,
            groupby=groupby,
            aggregates=aggregates,
            having=having,
            offset=offset,
            limit=limit,
            order=order,
        )
        if groupby and groupby[0] == 'state' and self.env.context.get('read_group_expand'):
            for group in groups:
                group['__fold'] = (group.get('state') == 'cancelled')
        return groups
