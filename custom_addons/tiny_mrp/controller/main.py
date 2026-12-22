import base64

import pytz

from odoo import http, fields, _
from odoo.http import request
from odoo.exceptions import UserError
from odoo.addons.portal.controllers.portal import CustomerPortal


def _make_fmt_dt(env):
    tz_name = env.context.get('tz') or env.user.tz or 'UTC'
    tz = pytz.timezone(tz_name)
    def fmt_dt(dt):
        if not dt:
            return '—'
        return pytz.utc.localize(dt).astimezone(tz).strftime('%d/%m/%Y %H:%M')
    return fmt_dt

_PRODUCTION_STATE_LABEL = {
    'draft': 'Nháp',
    'confirmed': 'Đã xác nhận',
    'progress': 'Đang thực hiện',
    'to_close': 'Cần đóng',
    'done': 'Hoàn thành',
    'cancel': 'Đã hủy',
}

# Thứ tự trạng thái trong danh sách lệnh sản xuất, sau mức ưu tiên
_PRODUCTION_STATE_ORDER = {'progress': 0, 'confirmed': 1, 'draft': 2}

_PRODUCTION_STATE_COLOR = {
    'draft': 'bg-secondary',
    'confirmed': 'bg-info text-dark',
    'progress': 'bg-primary',
    'to_close': 'bg-warning text-dark',
    'done': 'bg-success',
    'cancel': 'bg-danger',
}

_STATE_LABEL = {
    'pending': 'Chờ xử lý',
    'waiting': 'Chờ vật tư',
    'ready': 'Sẵn sàng',
    'progress': 'Đang thực hiện',
    'done': 'Hoàn thành',
    'blocked': 'Bị chặn',
}

_STATE_COLOR = {
    'pending': 'bg-warning text-dark',
    'waiting': 'bg-info text-dark',
    'ready': 'bg-success',
    'progress': 'bg-primary',
    'done': 'bg-secondary',
    'blocked': 'bg-danger',
}


class MrpPortal(CustomerPortal):

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'workorder_count' in counters:
            user = request.env.user
            values['workorder_count'] = request.env['mrp.workorder'].sudo().search_count([
                ('user_mrp_ids', 'in', user.id)
            ])
        if 'production_count' in counters:
            user = request.env.user
            values['production_count'] = request.env['mrp.production'].sudo().search_count([
                ('user_mrp_stock_ids', 'in', user.id),
                ('state', 'in', ('draft', 'confirmed', 'progress')),
            ])
        if 'supplement_count' in counters:
            values['supplement_count'] = request.env['mrp.material.supplement'].sudo().search_count(
                self._supplement_domain(request.env.user))
        return values

    @http.route('/my/workorders', auth='user', website=True, type='http')
    def portal_workorders(self, **kw):
        user = request.env.user
        workorders = request.env['mrp.workorder'].sudo().search([
            ('user_mrp_ids', 'in', user.id),
            ('state', 'not in', ('done', 'cancel')),
            ('production_id.date_start', '<=', fields.Datetime.now()),
            # Công đoạn rập luôn hiện; công đoạn khác chỉ hiện khi kho đã xác nhận (lệnh rập phụ cũ vẫn hiện như trước)
            '|', '|',
            ('is_pattern', '=', True),
            ('production_id.is_mrp_pattern', '=', True),
            ('production_id.state_stock', '=', 'confirmed'),
        ])
        workorders = self._sort_portal_workorders(workorders)
        active_times = request.env['mrp.workcenter.productivity'].sudo().search([
            ('user_mrp_id', '=', user.id),
            ('date_end', '=', False),
        ])
        active_wo_ids = set(active_times.mapped('workorder_id').ids)
        return request.render('tiny_mrp.portal_my_workorders', {
            'workorders': workorders,
            'active_wo_ids': active_wo_ids,
            'top_priority': self._get_top_workorder_priority(),
            'page_name': 'workorder',
            'state_label': _STATE_LABEL,
            'state_color': _STATE_COLOR,
        })

    def _sort_portal_workorders(self, workorders, block_reasons=None):
        """Công đoạn làm được ngay (Sẵn sàng/Đang thực hiện và không bị khóa) lên trước, rồi đến các công đoạn còn lại.
        Trong mỗi nhóm: thứ tự master Ưu tiên (chưa gán xếp cuối), ngày bắt đầu lệnh sản xuất, công đoạn rập trước."""
        if block_reasons is None:
            block_reasons = {wo.id: wo._get_flow_block_reason() for wo in workorders if wo.state == 'ready'}

        def is_workable(wo):
            return wo.state == 'progress' or (wo.state == 'ready' and not block_reasons.get(wo.id))

        return workorders.sorted(key=lambda wo: (
            not is_workable(wo),
            not wo.priority_id, wo.priority_id.sequence, wo.priority_id.id,
            wo.production_id.date_start or fields.Datetime.max, not wo.is_pattern, wo.id))

    def _get_product_image_src(self, product):
        if not product:
            return ''
        img = product.sudo().image_1920 or product.sudo().image_512 or product.sudo().image_256
        if not img:
            return ''
        if isinstance(img, bytes):
            img = img.decode('utf-8')
        return 'data:image/png;base64,' + img

    def _get_user_other_active_workorder(self, user, exclude_workorder_id):
        return request.env['mrp.workcenter.productivity'].sudo().search([
            ('user_mrp_id', '=', user.id),
            ('date_end', '=', False),
            ('workorder_id', '!=', exclude_workorder_id),
        ], limit=1)

    def _get_top_workorder_priority(self):
        """Mức ưu tiên cao nhất (thứ tự đầu tiên) trong master: hiển thị badge đỏ trên portal."""
        return request.env['mrp.workorder.priority'].sudo().search([], limit=1)

    def _workorder_detail_values(self, workorder, user, **extra):
        has_open_time = bool(workorder.time_ids.filtered(lambda t: not t.date_end))
        other_active = self._get_user_other_active_workorder(user, workorder.id)
        product = workorder.production_id.product_id
        vals = {
            'workorder': workorder,
            'top_priority': self._get_top_workorder_priority(),
            'has_open_time': has_open_time,
            'has_other_active': bool(other_active),
            'other_active_name': other_active.workorder_id.name if other_active else '',
            'flow_block_reason': workorder._get_flow_block_reason(),
            'product_image_src': self._get_product_image_src(product),
            'fmt_dt': _make_fmt_dt(request.env),
            'page_name': 'workorder',
            'state_label': _STATE_LABEL,
            'state_color': _STATE_COLOR,
            'mrp_reasons': request.env['mrp.reason'].sudo().search([]),
            'portal_user': user,
            'image_targets': workorder._get_image_target_workorders(),
            'can_send_image': self._can_send_workorder_image(workorder),
            'can_create_supplement': self._can_create_supplement(workorder),
        }
        vals.update(extra)
        return vals

    @http.route('/my/workorders/<int:workorder_id>', auth='user', website=True, type='http')
    def portal_workorder_detail(self, workorder_id, **kw):
        user = request.env.user
        workorder = request.env['mrp.workorder'].sudo().browse(workorder_id)
        if not workorder.exists() or user not in workorder.user_mrp_ids:
            return request.not_found()
        return request.render('tiny_mrp.portal_workorder_detail', self._workorder_detail_values(workorder, user))

    # ===================== ẢNH GỬI GIỮA CÁC CÔNG ĐOẠN =====================

    _WORKORDER_IMAGE_MAX_SIZE = 20 * 1024 * 1024  # 20MB mỗi ảnh trước khi thu nhỏ

    def _can_send_workorder_image(self, workorder):
        """Công đoạn đã hoàn thành vẫn gửi ảnh được, chỉ chặn khi công đoạn hoặc lệnh sản xuất đã huỷ."""
        return workorder.state != 'cancel' and workorder.production_state != 'cancel'

    def _workorder_image_response(self, workorder, user, error=None, image_return=None):
        """Trang trả về sau khi gửi/xoá ảnh. image_return cho phép module khác quay về trang của nó."""
        if error:
            return request.render('tiny_mrp.portal_workorder_detail',
                                  self._workorder_detail_values(workorder, user, error=error))
        return request.redirect('/my/workorders/%d#o_wo_images' % workorder.id)

    def _get_portal_workorder(self, workorder_id):
        """Lệnh công việc (sudo) nếu người dùng hiện tại là người thực hiện, không thì None."""
        workorder = request.env['mrp.workorder'].sudo().browse(workorder_id)
        if not workorder.exists() or request.env.user not in workorder.user_mrp_ids:
            return None
        return workorder

    @http.route('/my/workorders/<int:workorder_id>/images/send', auth='user', website=True, type='http',
                methods=['POST'])
    def portal_workorder_image_send(self, workorder_id, target_workorder_id=None, note=None, image_return=None,
                                    **kw):
        user = request.env.user
        workorder = self._get_portal_workorder(workorder_id)
        if not workorder:
            return request.not_found()
        error = None
        try:
            if not self._can_send_workorder_image(workorder):
                raise UserError(_('Images cannot be sent for the manufacturing order in its current state.'))
            targets = workorder._get_image_target_workorders()
            target = targets.filtered(lambda wo: str(wo.id) == (target_workorder_id or '').strip())
            if not target:
                raise UserError(_('Please select the work order to send the images to.'))
            files = [f for f in request.httprequest.files.getlist('images') if f and f.filename]
            if not files:
                raise UserError(_('Please choose at least one image.'))
            vals_list = []
            for file in files:
                data = file.read()
                if len(data) > self._WORKORDER_IMAGE_MAX_SIZE:
                    raise UserError(_('Image "%s" is larger than 20MB.', file.filename))
                if not (file.mimetype or '').startswith('image/'):
                    raise UserError(_('File "%s" is not an image.', file.filename))
                vals_list.append({
                    'workorder_id': workorder.id,
                    'target_workorder_id': target.id,
                    'user_id': user.id,
                    'note': (note or '').strip() or False,
                    'image': base64.b64encode(data),
                })
            request.env['mrp.workorder.image'].sudo().create(vals_list)
        except UserError as e:
            error = e.args[0] if e.args else str(e)
        except Exception as e:
            error = str(e)
        return self._workorder_image_response(workorder, user, error=error, image_return=image_return)

    @http.route('/my/workorders/<int:workorder_id>/images/<int:image_id>', auth='user', website=True,
                type='http')
    def portal_workorder_image(self, workorder_id, image_id, size=None, **kw):
        """Ảnh chỉ xem được từ công đoạn gửi hoặc công đoạn nhận."""
        workorder = self._get_portal_workorder(workorder_id)
        if not workorder:
            return request.not_found()
        image = workorder.sent_image_ids.filtered(lambda img: img.id == image_id)             or workorder.received_image_ids.filtered(lambda img: img.id == image_id)
        if not image:
            return request.not_found()
        field_name = 'image_256' if size == 'small' else 'image'
        stream = request.env['ir.binary']._get_image_stream_from(
            image, field_name, filename='workorder_image_%d' % image.id)
        return stream.get_response()

    @http.route('/my/workorders/<int:workorder_id>/images/<int:image_id>/delete', auth='user', website=True,
                type='http', methods=['POST'])
    def portal_workorder_image_delete(self, workorder_id, image_id, image_return=None, **kw):
        """Chỉ người gửi xoá được ảnh mình đã gửi."""
        user = request.env.user
        workorder = self._get_portal_workorder(workorder_id)
        if not workorder:
            return request.not_found()
        image = workorder.sent_image_ids.filtered(lambda img: img.id == image_id and img.user_id == user)
        if not image:
            return request.not_found()
        image.unlink()
        return self._workorder_image_response(workorder, user, image_return=image_return)

    @http.route('/my/workorders/<int:workorder_id>/action', auth='user', website=True, type='http', methods=['POST'])
    def portal_workorder_action(self, workorder_id, action=None, **kw):
        user = request.env.user
        workorder = request.env['mrp.workorder'].sudo().browse(workorder_id)
        if not workorder.exists() or user not in workorder.user_mrp_ids:
            return request.not_found()

        error = None
        try:
            if workorder.working_state == 'blocked':
                raise UserError(_('The work center is blocked, the action cannot be performed.'))
            if workorder.production_state in ('draft', 'done', 'cancel'):
                raise UserError(_('No actions are allowed on the manufacturing order in its current state.'))
            if workorder.state in ('done', 'cancel'):
                raise UserError(_('The work order is already finished or cancelled.'))

            has_open_time = bool(workorder.time_ids.filtered(lambda t: not t.date_end))

            if action == 'start':
                if has_open_time:
                    raise UserError(_('The work order has an unfinished session, please pause it first.'))
                other_active = self._get_user_other_active_workorder(user, workorder.id)
                if other_active:
                    raise UserError(_('You are working on work order "%s". Please pause it before starting a new one.',
                                      other_active.workorder_id.name))
                flow_block_reason = workorder._get_flow_block_reason()
                if flow_block_reason:
                    raise UserError(flow_block_reason)
                workorder.with_context(portal_user_id=user.id).button_start(bypass=True)
            elif action == 'pending':
                reason_id = kw.get('reason_id', '').strip()
                if not reason_id:
                    raise UserError(_('Please select a pause reason.'))
                reason = request.env['mrp.reason'].sudo().browse(int(reason_id))
                if not reason.exists():
                    raise UserError(_('Invalid pause reason.'))
                if not has_open_time or workorder.state != 'progress':
                    raise UserError(_('Invalid action. There is no open session.'))
                workorder.with_context(portal_user_id=user.id).button_pending()
                request.env['mrp.pause.reason'].sudo().create({
                    'reason_id': reason.id,
                    'user_id': user.id,
                    'workorder_id': workorder.id,
                })
            elif action in ('finish', 'pass'):
                if action == 'pass':
                    workorder.with_context(portal_user_id=user.id).action_pass()
                else:
                    if workorder.state != 'progress':
                        raise UserError(_('Invalid action. The work order is not in progress.'))
                    workorder.with_context(portal_user_id=user.id).button_finish()
                production = workorder.production_id
                if (production.is_mrp_pattern
                        and production.state not in ('done', 'cancel')
                        and all(wo.state == 'done' for wo in production.workorder_ids)):
                    production.action_done_pattern()
            else:
                raise UserError(_('Invalid action.'))
        except UserError as e:
            error = e.args[0] if e.args else str(e)
        except Exception as e:
            error = str(e)

        if error:
            return request.render('tiny_mrp.portal_workorder_detail',
                                  self._workorder_detail_values(workorder, user, error=error))

        return request.redirect('/my/workorders/%d' % workorder_id)

    @http.route('/my/productions', auth='user', website=True, type='http')
    def portal_productions(self, **kw):
        user = request.env.user
        MrpProduction = request.env['mrp.production'].sudo()
        base_domain = [
            ('user_mrp_stock_ids', 'in', user.id),
            ('state', 'in', ('draft', 'confirmed','progress')),
        ]
        productions_main = MrpProduction.search(
            base_domain + [('is_mrp_pattern', '=', False)], order='id desc'
        )
        # Lệnh có mức ưu tiên lên đầu theo thứ tự master (chưa gán xếp cuối), cùng mức thì
        # Đang thực hiện, Đã xác nhận, Nháp; cùng trạng thái thì lệnh mới trước
        productions_main = productions_main.sorted(key=lambda mo: (
            not mo.priority_id, mo.priority_id.sequence, mo.priority_id.id,
            _PRODUCTION_STATE_ORDER.get(mo.state, len(_PRODUCTION_STATE_ORDER)), -mo.id))
        productions_sub = MrpProduction.search([
            ('user_mrp_stock_ids', 'in', user.id),
            ('is_mrp_pattern', '=', True),
            ('state', '!=', 'cancel'),
        ], order='id desc') if user.is_mrp_pattern else MrpProduction.browse()
        return request.render('tiny_mrp.portal_my_productions', {
            'productions_main': productions_main,
            'productions_sub': productions_sub,
            'user_is_mrp': user.is_mrp_pattern,
            'page_name': 'production',
            'production_state_label': _PRODUCTION_STATE_LABEL,
            'production_state_color': _PRODUCTION_STATE_COLOR,
        })

    @http.route('/my/productions/<int:production_id>', auth='user', website=True, type='http')
    def portal_production_detail(self, production_id, **kw):
        user = request.env.user
        production = request.env['mrp.production'].sudo().browse(production_id)
        if not production.exists() or user not in production.user_mrp_stock_ids:
            return request.not_found()
        return request.render('tiny_mrp.portal_production_detail', {
            'production': production,
            'fmt_dt': _make_fmt_dt(request.env),
            'page_name': 'production',
            'production_state_label': _PRODUCTION_STATE_LABEL,
            'production_state_color': _PRODUCTION_STATE_COLOR,
            'user_is_mrp': user.is_mrp_pattern,
            'user_is_mrp_stock': user.is_mrp_stock,
        })

    @http.route('/my/productions/<int:production_id>/action', auth='user', website=True, type='http', methods=['POST'])
    def portal_production_action(self, production_id, action=None, **kw):
        user = request.env.user
        production = request.env['mrp.production'].sudo().browse(production_id)
        if not production.exists() or user not in production.user_mrp_stock_ids:
            return request.not_found()

        error = None
        try:
            if action == 'confirm':
                if not user.is_mrp_pattern:
                    raise UserError(_('You are not allowed to perform this action.'))
                if production.state != 'draft':
                    raise UserError(_('The manufacturing order is not in draft.'))
                production.action_confirm()
            elif action == 'confirm_pattern':
                if not user.is_mrp_pattern:
                    raise UserError(_('You are not allowed to perform this action.'))
                if production.state_pattern != 'draft':
                    raise UserError(_('The pattern status has already been confirmed.'))
                production.action_confirm_pattern()
            elif action == 'confirm_stock':
                if not user.is_mrp_stock:
                    raise UserError(_('You are not allowed to perform this action.'))
                if production.state_stock != 'draft':
                    raise UserError(_('The warehouse status has already been confirmed.'))
                production.action_confirm_stock()
            elif action == 'done_pattern':
                if not user.is_mrp_pattern:
                    raise UserError(_('You are not allowed to perform this action.'))
                if not production.is_mrp_pattern:
                    raise UserError(_('This is not a pattern order.'))
                if production.state in ('done', 'cancel'):
                    raise UserError(_('The manufacturing order is already done or cancelled.'))
                production.action_done_pattern()
            else:
                raise UserError(_('Invalid action.'))
        except UserError as e:
            error = e.args[0] if e.args else str(e)
        except Exception as e:
            error = str(e)

        if error:
            return request.render('tiny_mrp.portal_production_detail', {
                'production': production,
                'fmt_dt': _make_fmt_dt(request.env),
                'page_name': 'production',
                'production_state_label': _PRODUCTION_STATE_LABEL,
                'production_state_color': _PRODUCTION_STATE_COLOR,
                'error': error,
                'user_is_mrp': user.is_mrp_pattern,
                'user_is_mrp_stock': user.is_mrp_stock,
            })

        return request.redirect('/my/productions/%d' % production_id)

    def _portal_move_ctx(self, production, move, **extra):
        user = request.env.user
        return {
            'production': production,
            'move': move,
            'page_name': 'production',
            'production_state_label': _PRODUCTION_STATE_LABEL,
            'production_state_color': _PRODUCTION_STATE_COLOR,
            'user_is_mrp_stock': user.is_mrp_stock,
            # Nhân viên rập chỉ nhập số lượng NVL khi kho chưa xác nhận
            'user_can_edit_move': user.is_mrp_stock or (user.is_mrp_pattern and production.state_stock == 'draft'),
            **extra,
        }

    @http.route('/my/productions/<int:production_id>/move/<int:move_id>', auth='user', website=True, type='http')
    def portal_production_move_detail(self, production_id, move_id, edit=None, **kw):
        user = request.env.user
        production = request.env['mrp.production'].sudo().browse(production_id)
        if not production.exists() or user not in production.user_mrp_stock_ids or not (user.is_mrp_stock or user.is_mrp_pattern):
            return request.not_found()
        move = request.env['stock.move'].sudo().browse(move_id)
        if not move.exists() or move.raw_material_production_id.id != production_id:
            return request.not_found()
        edit_line = None
        if edit:
            try:
                edit_line = request.env['stock.move.line'].sudo().browse(int(edit))
                if not edit_line.exists() or edit_line.move_id.id != move_id:
                    edit_line = None
            except Exception:
                edit_line = None
        available_quants = request.env['stock.quant'].sudo().search([
            ('product_id', '=', move.product_id.id),
            ('location_id', 'child_of', move.location_id.id),
            ('quantity', '>', 0),
        ], order='lot_id asc, location_id asc').filtered(lambda q: q.available_quantity > 0)
        return request.render('tiny_mrp.portal_production_move_detail',
            self._portal_move_ctx(production, move, edit_line=edit_line,
                                  available_quants=available_quants))

    @http.route('/my/productions/<int:production_id>/move/<int:move_id>/save', auth='user', website=True, type='http', methods=['POST'])
    def portal_production_move_save(self, production_id, move_id, product_uom_qty=None, **kw):
        user = request.env.user
        production = request.env['mrp.production'].sudo().browse(production_id)
        if not production.exists() or user not in production.user_mrp_stock_ids or not (user.is_mrp_stock or user.is_mrp_pattern):
            return request.not_found()
        move = request.env['stock.move'].sudo().browse(move_id)
        if not move.exists() or move.raw_material_production_id.id != production_id:
            return request.not_found()
        error = None
        try:
            if production.state not in ('draft', 'confirmed', 'progress'):
                raise UserError(_('The manufacturing order cannot be edited in its current state.'))
            if not user.is_mrp_stock and production.state_stock != 'draft':
                raise UserError(_('The warehouse has already confirmed, pattern staff can no longer change material quantities.'))
            qty = float(product_uom_qty or 0)
            if qty <= 0:
                raise UserError(_('The quantity must be greater than 0.'))
            move.write({'product_uom_qty': qty})
        except (UserError, ValueError) as e:
            error = e.args[0] if hasattr(e, 'args') and e.args else str(e)
        except Exception as e:
            error = str(e)
        if error:
            return request.render('tiny_mrp.portal_production_move_detail',
                self._portal_move_ctx(production, move, error=error))
        return request.redirect('/my/productions/%d/move/%d' % (production_id, move_id))

    @http.route('/my/productions/<int:production_id>/move/<int:move_id>/add-line', auth='user', website=True, type='http', methods=['POST'])
    def portal_production_move_add_line(self, production_id, move_id, quant_id=None, lot_name=None, quantity=None, **kw):
        user = request.env.user
        production = request.env['mrp.production'].sudo().browse(production_id)
        if not production.exists() or user not in production.user_mrp_stock_ids or not user.is_mrp_stock:
            return request.not_found()
        move = request.env['stock.move'].sudo().browse(move_id)
        if not move.exists() or move.raw_material_production_id.id != production_id:
            return request.not_found()
        error = None
        try:
            if production.state not in ('draft', 'confirmed', 'progress'):
                raise UserError(_('The manufacturing order cannot be edited in its current state.'))
            vals = {
                'move_id': move.id,
                'product_id': move.product_id.id,
                'product_uom_id': move.product_uom.id,
                'location_id': move.location_id.id,
                'location_dest_id': move.location_dest_id.id,
                'company_id': move.company_id.id,
            }
            if quant_id:
                quant = request.env['stock.quant'].sudo().browse(int(quant_id))
                if not quant.exists() or quant.product_id.id != move.product_id.id:
                    raise UserError(_('Invalid lot.'))
                done_qty = sum(move.move_line_ids.mapped('quantity'))
                remaining = max(0.0, move.product_uom_qty - done_qty)
                auto_qty = max(0.0, min(quant.available_quantity, remaining)) if remaining > 0 else quant.available_quantity
                if auto_qty <= 0:
                    raise UserError(_('There is no available quantity left in this lot.'))
                vals.update({
                    'lot_id': quant.lot_id.id if quant.lot_id else False,
                    'location_id': quant.location_id.id,
                    'quantity': auto_qty,
                })
            else:
                qty = float(quantity or 0)
                if qty <= 0:
                    raise UserError(_('The quantity must be greater than 0.'))
                move._check_portal_free_qty(qty, move.product_uom)
                vals.update({
                    'lot_name': lot_name.strip() if lot_name and lot_name.strip() else False,
                    'quantity': qty,
                })
            request.env['stock.move.line'].sudo().create(vals)
        except (UserError, ValueError) as e:
            error = e.args[0] if hasattr(e, 'args') and e.args else str(e)
        except Exception as e:
            error = str(e)
        if error:
            available_quants = request.env['stock.quant'].sudo().search([
                ('product_id', '=', move.product_id.id),
                ('location_id', 'child_of', move.location_id.id),
                ('quantity', '>', 0),
            ], order='lot_id asc, location_id asc').filtered(lambda q: q.available_quantity > 0)
            return request.render('tiny_mrp.portal_production_move_detail',
                self._portal_move_ctx(production, move, error=error,
                                      available_quants=available_quants))
        return request.redirect('/my/productions/%d/move/%d' % (production_id, move_id))

    @http.route('/my/productions/<int:production_id>/move/<int:move_id>/line/<int:line_id>/save', auth='user', website=True, type='http', methods=['POST'])
    def portal_production_move_line_save(self, production_id, move_id, line_id, lot_name=None, quantity=None, **kw):
        user = request.env.user
        production = request.env['mrp.production'].sudo().browse(production_id)
        if not production.exists() or user not in production.user_mrp_stock_ids or not user.is_mrp_stock:
            return request.not_found()
        move = request.env['stock.move'].sudo().browse(move_id)
        if not move.exists() or move.raw_material_production_id.id != production_id:
            return request.not_found()
        line = request.env['stock.move.line'].sudo().browse(line_id)
        if not line.exists() or line.move_id.id != move_id:
            return request.not_found()
        error = None
        try:
            if production.state not in ('draft', 'confirmed', 'progress'):
                raise UserError(_('The manufacturing order cannot be edited in its current state.'))
            qty = float(quantity or 0)
            if qty <= 0:
                raise UserError(_('The quantity must be greater than 0.'))
            # Chỉ kiểm tra phần tăng thêm so với số đã nhập trước
            if qty > line.quantity:
                move._check_portal_free_qty(qty - line.quantity, line.product_uom_id)
            line.write({
                'lot_name': lot_name.strip() if lot_name and lot_name.strip() else False,
                'quantity': qty,
            })
        except (UserError, ValueError) as e:
            error = e.args[0] if hasattr(e, 'args') and e.args else str(e)
        except Exception as e:
            error = str(e)
        if error:
            return request.render('tiny_mrp.portal_production_move_detail',
                self._portal_move_ctx(production, move, edit_line=line, error=error))
        return request.redirect('/my/productions/%d/move/%d' % (production_id, move_id))

    @http.route('/my/productions/<int:production_id>/move/<int:move_id>/line/<int:line_id>/delete', auth='user', website=True, type='http', methods=['POST'])
    def portal_production_move_line_delete(self, production_id, move_id, line_id, **kw):
        user = request.env.user
        production = request.env['mrp.production'].sudo().browse(production_id)
        if not production.exists() or user not in production.user_mrp_stock_ids or not user.is_mrp_stock:
            return request.not_found()
        move = request.env['stock.move'].sudo().browse(move_id)
        if not move.exists() or move.raw_material_production_id.id != production_id:
            return request.not_found()
        line = request.env['stock.move.line'].sudo().browse(line_id)
        if not line.exists() or line.move_id.id != move_id:
            return request.not_found()
        error = None
        try:
            if production.state not in ('draft', 'confirmed', 'progress'):
                raise UserError(_('The manufacturing order cannot be edited in its current state.'))
            line.unlink()
        except (UserError, Exception) as e:
            error = e.args[0] if hasattr(e, 'args') and e.args else str(e)
        if error:
            return request.render('tiny_mrp.portal_production_move_detail',
                self._portal_move_ctx(production, move, error=error))
        return request.redirect('/my/productions/%d/move/%d' % (production_id, move_id))

    @http.route('/my/workorders/<int:workorder_id>/productivity', auth='user', website=True, type='http')
    def portal_workorder_productivity(self, workorder_id, **kw):
        user = request.env.user
        workorder = request.env['mrp.workorder'].sudo().browse(workorder_id)
        if not workorder.exists() or user not in workorder.user_mrp_ids:
            return request.not_found()
        return request.render('tiny_mrp.portal_workorder_productivity', {
            'workorder': workorder,
            'productivities': workorder.time_ids.sorted('date_start', reverse=True),
            'fmt_dt': _make_fmt_dt(request.env),
            'page_name': 'workorder',
            'state_label': _STATE_LABEL,
            'state_color': _STATE_COLOR,
        })

    # ===================== PHIẾU XUẤT BÙ NVL =====================

    def _can_create_supplement(self, workorder):
        """Công đoạn tạo phiếu xuất bù khi kho đã xác nhận NVL và lệnh/công đoạn chưa huỷ."""
        return (workorder.state != 'cancel' and workorder.production_state != 'cancel'
                and workorder.production_id.state_stock == 'confirmed')

    def _supplement_domain(self, user):
        """Nhân viên kho xem mọi phiếu, người khác chỉ xem phiếu do mình tạo."""
        return [] if user.is_mrp_stock else [('user_id', '=', user.id)]

    def _get_portal_supplement(self, supplement_id):
        user = request.env.user
        supplement = request.env['mrp.material.supplement'].sudo().browse(supplement_id)
        if not supplement.exists() or not supplement.filtered_domain(self._supplement_domain(user)):
            return None
        return supplement

    def _get_supplement_products(self):
        """NVL tìm được trên form xuất bù: mọi sản phẩm hàng hoá đang dùng (giống form yêu cầu phê duyệt)."""
        return request.env['product.product'].sudo().search([('type', '=', 'consu')], order='name')

    def _supplement_form_values(self, workorder, form=None, **extra):
        """Form mới điền sẵn NVL của lệnh có số lượng khác 0, số lượng xuất bù để trống cho người dùng nhập."""
        moves = workorder.production_id._get_supplement_moves()
        form = form or {'lines': [(str(product.id), '') for product in moves.product_id] or [('', '')]}
        line_products = request.env['product.product'].sudo().browse(
            [int(pid) for pid, _qty in form['lines'] if (pid or '').isdigit()]).exists()
        mo_qty = {}
        for move in moves:
            key = str(move.product_id.id)
            mo_qty.setdefault(key, []).append('%g %s' % (move.product_uom_qty, move.product_uom.name))
        vals = {
            'workorder': workorder,
            'products': self._get_supplement_products(),
            'product_names': {str(p.id): p.display_name for p in line_products},
            'mo_qty': {key: ' + '.join(values) for key, values in mo_qty.items()},
            'form_lines': form['lines'],
            'page_name': 'material_supplement',
            'today': fields.Date.context_today(request.env.user),
            'form': form,
        }
        vals.update(extra)
        return vals

    @http.route('/my/workorders/<int:workorder_id>/supplement/new', auth='user', website=True, type='http')
    def portal_supplement_new(self, workorder_id, **kw):
        workorder = self._get_portal_workorder(workorder_id)
        if not workorder:
            return request.not_found()
        if not self._can_create_supplement(workorder):
            return request.redirect('/my/workorders/%d' % workorder.id)
        return request.render('tiny_mrp.portal_material_supplement_form', self._supplement_form_values(workorder))

    @http.route('/my/workorders/<int:workorder_id>/supplement/create', auth='user', website=True, type='http',
                methods=['POST'])
    def portal_supplement_create(self, workorder_id, reason=None, **kw):
        user = request.env.user
        workorder = self._get_portal_workorder(workorder_id)
        if not workorder:
            return request.not_found()
        form = request.httprequest.form
        product_ids = form.getlist('product_id')
        quantities = form.getlist('quantity')
        try:
            if not self._can_create_supplement(workorder):
                raise UserError(_('Material supplement slips cannot be created for this work order.'))
            reason = (reason or '').strip()
            if not reason:
                raise UserError(_('Please enter the reason.'))
            lines = []
            for product_id, quantity in zip(product_ids, quantities):
                # Dòng không nhập số lượng (kể cả dòng NVL điền sẵn) thì bỏ qua
                if not (quantity or '').strip():
                    continue
                product_id = (product_id or '').strip()
                product = request.env['product.product'].sudo().browse(
                    int(product_id) if product_id.isdigit() else []).exists()
                if not product or product.type != 'consu':
                    raise UserError(_('Please select a material for every line with a quantity.'))
                try:
                    qty = float((quantity or '').replace(',', '.'))
                except ValueError:
                    raise UserError(_('Invalid quantity for "%s".', product.display_name))
                if qty <= 0:
                    raise UserError(_('The quantity of "%s" must be greater than 0.', product.display_name))
                lines.append((0, 0, {'product_id': product.id, 'quantity': qty}))
            if not lines:
                raise UserError(_('Please add at least one material.'))
            supplement = request.env['mrp.material.supplement'].sudo().create({
                'workorder_id': workorder.id,
                'user_id': user.id,
                'reason': reason,
                # Nhân viên luôn là người đang tạo phiếu
                'employee_user_id': user.id,
                'line_ids': lines,
            })
        except UserError as e:
            error = e.args[0] if e.args else str(e)
            return request.render('tiny_mrp.portal_material_supplement_form', self._supplement_form_values(
                workorder, error=error,
                form={'reason': reason, 'lines': list(zip(product_ids, quantities))}))
        return request.redirect('/my/material-supplements/%d' % supplement.id)

    @http.route('/my/material-supplements', auth='user', website=True, type='http')
    def portal_supplements(self, state=None, **kw):
        user = request.env.user
        domain = self._supplement_domain(user)
        if state in ('draft', 'confirmed', 'cancel'):
            domain = domain + [('state', '=', state)]
        supplements = request.env['mrp.material.supplement'].sudo().search(domain, limit=500)
        return request.render('tiny_mrp.portal_my_material_supplements', {
            'supplements': supplements,
            'state_filter': state,
            'is_stock_user': user.is_mrp_stock,
            'page_name': 'material_supplement',
        })

    @http.route('/my/material-supplements/<int:supplement_id>', auth='user', website=True, type='http')
    def portal_supplement_detail(self, supplement_id, **kw):
        supplement = self._get_portal_supplement(supplement_id)
        if not supplement:
            return request.not_found()
        return request.render('tiny_mrp.portal_material_supplement_detail', self._supplement_detail_values(supplement))

    def _supplement_detail_values(self, supplement, **extra):
        vals = {
            'supplement': supplement,
            'can_confirm': request.env.user.is_mrp_stock and supplement.state == 'draft',
            'can_cancel': supplement._user_can_cancel(request.env.user),
            'fmt_dt': _make_fmt_dt(request.env),
            'page_name': 'material_supplement',
        }
        vals.update(extra)
        return vals

    @http.route('/my/material-supplements/<int:supplement_id>/confirm', auth='user', website=True, type='http',
                methods=['POST'])
    def portal_supplement_confirm(self, supplement_id, **kw):
        supplement = self._get_portal_supplement(supplement_id)
        if not supplement:
            return request.not_found()
        try:
            supplement.with_user(request.env.user).sudo().action_confirm()
        except UserError as e:
            return request.render('tiny_mrp.portal_material_supplement_detail', self._supplement_detail_values(
                supplement, error=e.args[0] if e.args else str(e)))
        return request.redirect('/my/material-supplements/%d' % supplement.id)

    @http.route('/my/material-supplements/<int:supplement_id>/cancel', auth='user', website=True, type='http',
                methods=['POST'])
    def portal_supplement_cancel(self, supplement_id, **kw):
        supplement = self._get_portal_supplement(supplement_id)
        if not supplement:
            return request.not_found()
        try:
            supplement.with_user(request.env.user).sudo().action_cancel()
        except UserError as e:
            return request.render('tiny_mrp.portal_material_supplement_detail', self._supplement_detail_values(
                supplement, error=e.args[0] if e.args else str(e)))
        return request.redirect('/my/material-supplements/%d' % supplement.id)
