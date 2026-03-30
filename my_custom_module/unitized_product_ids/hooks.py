# -*- coding: utf-8 -*-
from odoo import api, SUPERUSER_ID

def post_init_hook(cr, registry):
    """Create access rights for the Excel import wizard without relying on model external IDs."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    model = env['ir.model'].sudo().search([('model', '=', 'stock.import.units.wizard')], limit=1)
    if not model:
        return
    group = env.ref('stock.group_stock_user', raise_if_not_found=False)
    if not group:
        return
    access = env['ir.model.access'].sudo().search([
        ('model_id', '=', model.id),
        ('group_id', '=', group.id),
    ], limit=1)
    if not access:
        env['ir.model.access'].sudo().create({
            'name': 'access.stock.import.units.wizard',
            'model_id': model.id,
            'group_id': group.id,
            'perm_read': True,
            'perm_write': True,
            'perm_create': True,
            'perm_unlink': True,
        })
