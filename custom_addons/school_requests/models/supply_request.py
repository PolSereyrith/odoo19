from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class SchoolSupplyRequest(models.Model):
    _name = 'school.supply.request'
    _description = 'Student Supplies Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'request_date desc, id desc'
    _rec_name = 'name'
    _approval_audit_fields = {'approved_at', 'approved_by'}

    name = fields.Char(
        string='Request Reference', required=True, readonly=True,
        copy=False, default='New', tracking=True, index=True,
    )
    student_id = fields.Many2one(
        'school.student', string='Student', required=True, readonly=True,
        index=True, ondelete='restrict', tracking=True,
    )
    student_code = fields.Char(related='student_id.student_id', string='Student ID', readonly=True)
    classroom_id = fields.Many2one(related='student_id.class_id', string='Class', store=True, readonly=True)
    request_date = fields.Date(string='Request Date', required=True, default=fields.Date.context_today, readonly=True)
    needed_date = fields.Date(string='Needed By')
    justification = fields.Text(string='Reason / Explanation', required=True, tracking=True)
    line_ids = fields.One2many(
        'school.supply.request.line', 'request_id', string='Requested Supplies',
        copy=True,
    )
    vendor_id = fields.Many2one(
        'res.partner', string='Preferred Supplier', domain=[('supplier_rank', '>', 0)],
        tracking=True,
        help='Selected by the school administrator before creating the RFQ.',
    )
    purchase_order_id = fields.Many2one(
        'purchase.order', string='Purchase RFQ / Order', readonly=True,
        copy=False, ondelete='set null', tracking=True,
    )
    purchase_order_state = fields.Selection(related='purchase_order_id.state', string='Purchase Status', readonly=True)
    rejection_reason = fields.Text(string='Reason for Rejection', tracking=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Pending Approval'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('rfq_created', 'RFQ Created'),
        ('cancelled', 'Cancelled'),
    ], string='Status', required=True, default='draft', tracking=True, index=True)
    submitted_at = fields.Datetime(string='Submitted On', readonly=True)
    approved_at = fields.Datetime(string='Approved On', readonly=True)
    approved_by = fields.Many2one('res.users', string='Approved By', readonly=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True,
        default=lambda self: self.env.company, index=True,
    )

    _needed_date_constraint = models.Constraint(
        'CHECK(needed_date IS NULL OR needed_date >= request_date)',
        'The requested delivery date cannot be before the request date.',
    )

    @api.model
    def _is_school_admin(self):
        return (
            self.env.su
            or self.env.user.has_group('base.group_system')
            or self.env.user.has_group('school_system.group_school_admin')
        )

    @api.model
    def _current_student(self):
        students = self.env['school.student'].sudo().search([
            ('user_id', '=', self.env.uid),
        ], limit=2)
        if not students:
            raise UserError(_('No student profile is linked to your login. Please contact the school administrator.'))
        if len(students) > 1:
            raise AccessError(_('More than one student profile is linked to your login. Please contact the school administrator.'))
        return students

    @api.model
    def default_get(self, fields_list):
        """Pre-fill the readonly student identity fields on the new form."""
        defaults = super().default_get(fields_list)
        is_student = self.env.user.has_group('school_system.group_school_student')
        if is_student and not self._is_school_admin() and 'student_id' in fields_list:
            student = self._current_student()
            defaults['student_id'] = student.id
            if 'company_id' in fields_list and not defaults.get('company_id'):
                defaults['company_id'] = self.env.company.id
        return defaults

    @api.model_create_multi
    def create(self, vals_list):
        is_admin = self._is_school_admin()
        is_student = self.env.user.has_group('school_system.group_school_student')
        if not is_admin and not is_student:
            raise AccessError(_('Only students and school administrators can create supplies requests.'))
        current_student = self._current_student() if is_student and not is_admin else False
        for index, original_vals in enumerate(vals_list):
            vals = dict(original_vals)
            if is_student and not is_admin:
                allowed_create_fields = {'needed_date', 'justification', 'line_ids'}
                vals = {key: value for key, value in vals.items() if key in allowed_create_fields}
                vals.update({
                    'student_id': current_student.id,
                    'state': 'draft',
                    'purchase_order_id': False,
                    'vendor_id': False,
                    'company_id': self.env.company.id,
                })
            if not vals.get('name') or vals.get('name') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('school.supply.request') or 'SR/NEW'
            vals_list[index] = vals
        return super().create(vals_list)

    def write(self, vals):
        vals = dict(vals)
        transitioning = self.filtered(
            lambda request: request.state != vals.get('state')
        ) if 'state' in vals else self.browse()
        if transitioning and not self.env.su:
            raise AccessError(_('Use the request workflow buttons to change its status.'))
        if self._approval_audit_fields.intersection(vals) and not self.env.su and not transitioning:
            raise AccessError(_('Approval audit fields are system-managed.'))

        approving = transitioning.filtered(
            lambda request: vals.get('state') == 'approved'
        )
        if approving:
            for request in approving:
                if not request.line_ids:
                    raise UserError(_('A request must contain at least one supply item.'))
                if not (request.student_id.user_id.email or request.student_id.email):
                    raise UserError(
                        _('Add an email address to the student or their user account before approving this request.')
                    )
            if not self.env.su:
                vals['approved_by'] = self.env.user.id
                vals['approved_at'] = fields.Datetime.now()
            else:
                vals.setdefault('approved_by', self.env.user.id)
                vals.setdefault('approved_at', fields.Datetime.now())
            vals['rejection_reason'] = False

        if transitioning:
            result = super().write(vals)
            if approving:
                template = self.env.ref(
                    'school_requests.mail_template_school_supply_request_approved'
                )
                for request in approving:
                    recipient = request.student_id.user_id.email or request.student_id.email
                    template.send_mail(
                        request.id,
                        force_send=False,
                        email_values={'email_to': recipient},
                    )
            return result

        if self._is_school_admin():
            return super().write(vals)
        user = self.env.user
        if user.has_group('school_system.group_school_student'):
            allowed = {'needed_date', 'justification', 'line_ids'}
            if set(vals) - allowed:
                raise AccessError(_('Students can only edit their own draft supply request details.'))
            if any(req.student_id.user_id.id != user.id or req.state != 'draft' for req in self):
                raise AccessError(_('Only your own draft supplies requests can be edited.'))
            return super().write(vals)
        raise AccessError(_('You do not have permission to modify supplies requests.'))

    def unlink(self):
        if self._is_school_admin():
            return super().unlink()
        if not self.env.user.has_group('school_system.group_school_student'):
            raise AccessError(_('Only administrators can delete supplies requests.'))
        if any(req.student_id.user_id.id != self.env.uid or req.state != 'draft' for req in self):
            raise AccessError(_('Only your own draft supplies requests can be deleted.'))
        return super().unlink()

    def _check_student_owner(self):
        if self._is_school_admin():
            return
        if not self.env.user.has_group('school_system.group_school_student'):
            raise AccessError(_('Only the requesting student can perform this action.'))
        if any(req.student_id.user_id.id != self.env.uid for req in self):
            raise AccessError(_('You can only act on your own supplies requests.'))

    def _check_admin(self):
        if not self._is_school_admin():
            raise AccessError(_('Only a school administrator can approve requests or create purchase RFQs.'))

    def action_submit(self):
        for request in self:
            request._check_student_owner()
            if request.state != 'draft':
                raise UserError(_('Only draft supplies requests can be submitted.'))
            if not request.line_ids:
                raise UserError(_('Add at least one supply item before submitting the request.'))
            if not request.justification:
                raise UserError(_('Enter a reason for this supplies request.'))
            invalid_lines = request.line_ids.filtered(
                lambda line: not line.product_id or not line.product_id.active or not line.product_id.purchase_ok or line.quantity <= 0
            )
            if invalid_lines:
                raise ValidationError(_('Every requested item must be a purchasable product with a quantity greater than zero.'))
            request.sudo().write({
                'state': 'submitted',
                'submitted_at': fields.Datetime.now(),
            })
            request.message_post(body=_('Supplies request submitted for administrator approval.'))
        return True

    def action_approve(self):
        self._check_admin()
        for request in self:
            if request.state != 'submitted':
                raise UserError(_('Only pending supplies requests can be approved.'))
            request.sudo().write({
                'state': 'approved',
                'approved_at': fields.Datetime.now(),
                'approved_by': self.env.user.id,
                'rejection_reason': False,
            })
            request.message_post(body=_('Supplies request approved by %s.', self.env.user.display_name))
        return True

    def action_reject(self):
        self._check_admin()
        for request in self:
            if request.state != 'submitted':
                raise UserError(_('Only pending supplies requests can be rejected.'))
            if not request.rejection_reason:
                raise UserError(_('Enter a reason for rejecting this supplies request.'))
            request.sudo().write({
                'state': 'rejected',
            })
            request.message_post(body=_('Supplies request rejected by %s.', self.env.user.display_name))
        return True

    def action_create_purchase_order(self):
        self._check_admin()
        self.ensure_one()
        if self.purchase_order_id:
            return self.action_open_purchase_order()
        if self.state != 'approved':
            raise UserError(_('Approve the supplies request before creating a purchase RFQ.'))
        if not self.vendor_id:
            raise UserError(_('Select a preferred supplier before creating the purchase RFQ.'))
        if not self.line_ids:
            raise UserError(_('There are no supply items to purchase.'))

        company = self.company_id or self.env.company
        # Approval is explicitly restricted to School Administrators above.
        # Use sudo only after that business-role check so the RFQ can be
        # created even when the custom role has limited model ACLs.
        PurchaseOrder = self.env['purchase.order'].sudo().with_company(company)
        order = PurchaseOrder.create({
            'partner_id': self.vendor_id.id,
            'company_id': company.id,
            'origin': self.name,
            'school_supply_request_id': self.id,
        })
        PurchaseOrderLine = self.env['purchase.order.line'].sudo().with_company(company)
        for request_line in self.line_ids:
            product = request_line.product_id.with_company(company)
            PurchaseOrderLine.create({
                'order_id': order.id,
                'product_id': product.id,
                'product_qty': request_line.quantity,
                'product_uom_id': product.uom_id.id,
                'date_planned': fields.Datetime.now(),
                'name': product.with_context(lang=self.vendor_id.lang or self.env.lang).display_name,
            })
        self.sudo().write({
            'purchase_order_id': order.id,
            'state': 'rfq_created',
        })
        self.message_post(body=_('Draft purchase quotation %s was created. Open it in the Purchase app to review, confirm and send it to the supplier.', order.name))
        return self.action_open_purchase_order()

    def action_open_purchase_order(self):
        self._check_admin()
        self.ensure_one()
        if not self.purchase_order_id:
            raise UserError(_('No purchase RFQ has been created yet.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Purchase RFQ'),
            'res_model': 'purchase.order',
            'view_mode': 'form',
            'res_id': self.purchase_order_id.id,
            'target': 'current',
        }

    def action_cancel(self):
        for request in self:
            if self._is_school_admin():
                pass
            else:
                request._check_student_owner()
            if request.state not in ('draft', 'submitted'):
                raise UserError(_('Only draft or pending supplies requests can be cancelled.'))
            request.sudo().write({'state': 'cancelled'})
            request.message_post(body=_('Supplies request cancelled.'))
        return True


class SchoolSupplyRequestLine(models.Model):
    _name = 'school.supply.request.line'
    _description = 'Student Supplies Request Line'
    _order = 'id'

    request_id = fields.Many2one(
        'school.supply.request', string='Request', required=True,
        ondelete='cascade', index=True,
    )
    product_id = fields.Many2one(
        'product.product', string='Supply Item', required=True,
        domain="[('purchase_ok', '=', True), ('active', '=', True)]",
        ondelete='restrict',
    )
    quantity = fields.Float(string='Quantity', required=True, default=1.0, digits='Product Unit')
    uom_id = fields.Many2one('uom.uom', string='Unit', related='product_id.uom_id', readonly=True)
    line_note = fields.Char(string='Notes')

    _positive_quantity_constraint = models.Constraint(
        'CHECK(quantity > 0)',
        'The requested quantity must be greater than zero.',
    )

    @api.model
    def _is_school_admin(self):
        return (
            self.env.su
            or self.env.user.has_group('base.group_system')
            or self.env.user.has_group('school_system.group_school_admin')
        )

    def _check_parent_editable(self, request):
        if self._is_school_admin():
            if request.state != 'draft':
                raise AccessError(_('Supply request lines are locked after submission.'))
            return
        if not self.env.user.has_group('school_system.group_school_student'):
            raise AccessError(_('Only students can add or edit supply request lines.'))
        if request.student_id.user_id.id != self.env.uid or request.state != 'draft':
            raise AccessError(_('You can only edit items on your own draft supplies request.'))

    @api.model_create_multi
    def create(self, vals_list):
        requests = self.env['school.supply.request']
        for vals in vals_list:
            request = requests.browse(vals.get('request_id')).exists()
            if not request:
                raise ValidationError(_('A supply request is required for every line.'))
            self._check_parent_editable(request)
            product = self.env['product.product'].browse(vals.get('product_id')).exists()
            if not product or not product.active or not product.purchase_ok:
                raise ValidationError(_('Choose an active product that can be purchased.'))
            if vals.get('quantity', 1.0) <= 0:
                raise ValidationError(_('The requested quantity must be greater than zero.'))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.su:
            return super().write(vals)
        for line in self:
            self._check_parent_editable(line.request_id)
            if 'request_id' in vals and vals['request_id'] != line.request_id.id:
                raise AccessError(_('A request item cannot be moved to another request.'))
            product_id = vals.get('product_id', line.product_id.id)
            product = self.env['product.product'].browse(product_id).exists()
            if not product or not product.active or not product.purchase_ok:
                raise ValidationError(_('Choose an active product that can be purchased.'))
            if vals.get('quantity', line.quantity) <= 0:
                raise ValidationError(_('The requested quantity must be greater than zero.'))
        return super().write(vals)

    def unlink(self):
        for line in self:
            self._check_parent_editable(line.request_id)
        return super().unlink()


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    _school_approval_fields = {
        'school_approval_reference',
        'school_approved_by',
        'school_approved_at',
    }

    school_supply_request_id = fields.Many2one(
        'school.supply.request', string='School Supplies Request',
        readonly=True, copy=False, index=True, ondelete='set null',
    )
    school_approval_reference = fields.Char(
        string='School Approval Reference', readonly=True, copy=False,
    )
    school_approved_by = fields.Many2one(
        'res.users', string='School Approved By', readonly=True, copy=False,
    )
    school_approved_at = fields.Datetime(
        string='School Approved On', readonly=True, copy=False,
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(
            self._school_approval_fields.intersection(vals)
            for vals in vals_list
        ):
            raise AccessError(_('School approval audit fields are system-managed.'))
        return super().create(vals_list)

    def write(self, vals):
        if self._school_approval_fields.intersection(vals) and not self.env.su:
            raise AccessError(_('School approval audit fields are system-managed.'))
        return super().write(vals)

    def button_approve(self, force=False):
        result = super().button_approve(force=force)
        approved_orders = self.filtered(
            lambda order: order.state == 'purchase' and order.school_supply_request_id
        )
        for order in approved_orders:
            order.sudo().write({
                'school_approval_reference': order.school_supply_request_id.name,
                'school_approved_by': self.env.user.id,
                'school_approved_at': fields.Datetime.now(),
            })
        return result


class SchoolProcurementPartner(models.Model):
    """Business profile fields used to qualify and review school suppliers."""

    _inherit = 'res.partner'

    school_supplier_code = fields.Char(
        string='School Supplier Code', copy=False, index=True,
    )
    school_supplier_category = fields.Selection(
        [
            ('stationery', 'Stationery'),
            ('technology', 'Technology'),
            ('facilities', 'Facilities'),
            ('other', 'Other'),
        ],
        string='School Supplier Category',
    )
    school_supplier_review_date = fields.Date(
        string='Last School Supplier Review',
    )


class SchoolSupplyRequestReport(models.Model):
    """Read-only SQL reporting rows for submitted supply request lines."""

    _name = 'school.supply.request.report'
    _description = 'School Supply Request Analysis'
    _auto = False
    _rec_name = 'request_id'
    _order = 'request_date desc, id desc'

    request_id = fields.Many2one(
        'school.supply.request', string='Request', readonly=True,
    )
    request_date = fields.Date(string='Request Date', readonly=True)
    needed_date = fields.Date(string='Needed By', readonly=True)
    student_id = fields.Many2one('school.student', string='Student', readonly=True)
    classroom_id = fields.Many2one('school.classroom', string='Class', readonly=True)
    product_id = fields.Many2one('product.product', string='Product', readonly=True)
    uom_id = fields.Many2one('uom.uom', string='Unit', readonly=True)
    quantity = fields.Float(string='Requested Quantity', readonly=True, aggregator='sum')
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('submitted', 'Pending Approval'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
            ('rfq_created', 'RFQ Created'),
            ('cancelled', 'Cancelled'),
        ],
        string='Request Status',
        readonly=True,
    )
    company_id = fields.Many2one('res.company', string='Company', readonly=True)

    def init(self):
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW school_supply_request_report AS (
                SELECT
                    line.id AS id,
                    request.id AS request_id,
                    request.request_date AS request_date,
                    request.needed_date AS needed_date,
                    request.student_id AS student_id,
                    request.classroom_id AS classroom_id,
                    line.product_id AS product_id,
                    template.uom_id AS uom_id,
                    line.quantity AS quantity,
                    request.state AS state,
                    request.company_id AS company_id
                FROM school_supply_request_line AS line
                JOIN school_supply_request AS request
                    ON request.id = line.request_id
                JOIN product_product AS product
                    ON product.id = line.product_id
                JOIN product_template AS template
                    ON template.id = product.product_tmpl_id
            )
        """)

    def action_export_xlsx(self):
        self.check_access('read')
        ids = ','.join(str(record_id) for record_id in self.ids)
        return {
            'type': 'ir.actions.act_url',
            'url': f'/school_requests/report/xlsx?ids={ids}',
            'target': 'self',
        }
