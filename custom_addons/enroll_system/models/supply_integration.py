from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class EnrollmentMajorBook(models.Model):
    _inherit = 'enroll.major.book'

    internal_reference = fields.Char(
        string='Internal Reference', copy=False, index=True,
        help='SKU used by Odoo Purchase, Inventory, and Invoicing.',
    )
    purchase_cost = fields.Monetary(
        string='Purchase Cost', currency_field='currency_id', default=0.0,
        help='Cost used by Odoo purchasing and product valuation. The existing Price remains the student/customer selling price.',
    )
    product_tmpl_id = fields.Many2one(
        'product.template', string='Odoo Product', readonly=True, copy=False,
        ondelete='restrict', index=True,
        help='The linked Odoo product used by Purchase, Inventory, and Invoicing.',
    )
    product_variant_id = fields.Many2one(
        'product.product', string='Product Variant',
        related='product_tmpl_id.product_variant_id', readonly=True,
    )
    qty_available = fields.Float(
        string='On Hand', related='product_tmpl_id.qty_available', readonly=True,
    )
    incoming_qty = fields.Float(
        string='Incoming', related='product_tmpl_id.incoming_qty', readonly=True,
    )
    outgoing_qty = fields.Float(
        string='Outgoing', related='product_tmpl_id.outgoing_qty', readonly=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_odoo_products()
        return records

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get('skip_supply_product_sync') and {
            'name', 'price', 'purchase_cost', 'image_1920', 'internal_reference'
        }.intersection(vals):
            self._sync_odoo_products()
        return result

    def _sync_odoo_products(self):
        """Create one standard Odoo product per book and keep catalogue data aligned.

        The Supplies catalogue is the source for the product name, SKU, cover,
        sales price, and configured purchase cost. Supplier pricelists, taxes,
        accounts, and stock rules remain configurable on the standard product.
        """
        ProductTemplate = self.env['product.template'].sudo().with_company(self.env.company)
        for book in self.sudo():
            if not book.internal_reference:
                book.with_context(skip_supply_product_sync=True).write({
                    'internal_reference': 'BOOK-%05d' % book.id,
                })
            product_vals = {
                'name': book.name,
                'default_code': book.internal_reference,
                'type': 'consu',       # Odoo 19 goods
                'is_storable': True,   # Enable on-hand and forecast stock tracking
                'sale_ok': True,
                'purchase_ok': True,
                # Odoo product prices use the active company's currency; the
                # Supplies catalogue can be configured per Programme currency.
                'list_price': book.currency_id._convert(
                    book.price, self.env.company.currency_id, self.env.company,
                    fields.Date.context_today(book),
                ) if book.currency_id and book.currency_id != self.env.company.currency_id else book.price,
                'standard_price': book.currency_id._convert(
                    book.purchase_cost, self.env.company.currency_id, self.env.company,
                    fields.Date.context_today(book),
                ) if book.currency_id and book.currency_id != self.env.company.currency_id else book.purchase_cost,
                'image_1920': book.with_context(bin_size=False).image_1920 or False,
            }
            if book.product_tmpl_id:
                book.product_tmpl_id.with_context(skip_supply_book_sync=True).write(product_vals)
            else:
                product = ProductTemplate.create(product_vals)
                book.with_context(skip_supply_product_sync=True).write({
                    'product_tmpl_id': product.id,
                })

    def action_open_odoo_product(self):
        self.ensure_one()
        if not self.product_tmpl_id:
            self._sync_odoo_products()
        product = self.product_tmpl_id
        if not product:
            raise UserError('The linked Odoo product could not be created.')
        return {
            'type': 'ir.actions.act_window',
            'name': 'Odoo Product',
            'res_model': 'product.template',
            'view_mode': 'form',
            'res_id': product.id,
            'target': 'current',
        }

    @api.constrains('purchase_cost')
    def _check_purchase_cost(self):
        for book in self:
            if book.purchase_cost < 0:
                raise ValidationError('Purchase cost cannot be negative.')


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    enroll_major_book_ids = fields.One2many(
        'enroll.major.book', 'product_tmpl_id', string='Supplies Catalogue Entries',
    )

    def write(self, vals):
        result = super().write(vals)
        if self.env.context.get('skip_supply_book_sync'):
            return result

        sync_fields = {'name', 'default_code', 'list_price', 'standard_price', 'image_1920'}
        changed = sync_fields.intersection(vals)
        if not changed:
            return result

        for product in self:
            books = self.env['enroll.major.book'].sudo().search(
                [('product_tmpl_id', '=', product.id)]
            )
            if not books:
                continue

            company_currency = self.env.company.currency_id
            conversion_date = fields.Date.context_today(product)
            for book in books:
                book_currency = book.currency_id or company_currency
                book_vals = {}
                if 'name' in changed:
                    book_vals['name'] = product.name
                if 'default_code' in changed:
                    book_vals['internal_reference'] = product.default_code
                if 'list_price' in changed:
                    book_vals['price'] = company_currency._convert(
                        product.list_price, book_currency, self.env.company, conversion_date,
                    ) if company_currency != book_currency else product.list_price
                if 'standard_price' in changed:
                    # standard_price is company-dependent in Odoo. This sync
                    # writes the active company's cost to the single catalogue
                    # cost field; multi-company deployments should maintain a
                    # dedicated cost per company before enabling this direction.
                    book_vals['purchase_cost'] = company_currency._convert(
                        product.standard_price, book_currency, self.env.company, conversion_date,
                    ) if company_currency != book_currency else product.standard_price
                if 'image_1920' in changed:
                    book_vals['image_1920'] = product.with_context(bin_size=False).image_1920 or False
                if book_vals:
                    book.with_context(skip_supply_product_sync=True).write(book_vals)
        return result


class EnrollmentBookLine(models.Model):
    _inherit = 'enroll.enrollment.book.line'

    product_id = fields.Many2one(
        'product.product', string='Odoo Product',
        related='book_id.product_tmpl_id.product_variant_id', readonly=True,
    )


class EnrollmentStudent(models.Model):
    _inherit = 'enroll.student'

    partner_id = fields.Many2one(
        'res.partner', string='Invoice Contact', copy=False, ondelete='set null',
        help='Customer contact used for book invoices. Created automatically when the first book invoice is prepared.',
    )

    def _get_or_create_invoice_partner(self):
        self.ensure_one()
        if self.partner_id:
            return self.partner_id
        partner = self.env['res.partner'].sudo().create({
            'name': self.name or self.student_id,
            'email': self.email or False,
            'phone': self.phone or False,
            'street': self.address or False,
            'company_type': 'person',
        })
        self.sudo().write({'partner_id': partner.id})
        return partner


class EnrollmentEnrollment(models.Model):
    _inherit = 'enroll.enrollment'

    book_invoice_ids = fields.One2many(
        'account.move', 'enroll_enrollment_id', string='Book Invoices', readonly=True,
    )
    book_invoice_count = fields.Integer(
        string='Book Invoices', compute='_compute_book_invoice_count',
    )

    @api.depends('book_invoice_ids', 'book_invoice_ids.is_enrollment_book_invoice')
    def _compute_book_invoice_count(self):
        for enrollment in self:
            enrollment.book_invoice_count = len(
                enrollment.book_invoice_ids.filtered('is_enrollment_book_invoice')
            )

    def action_create_book_invoice(self):
        self.ensure_one()
        if not self.book_line_ids:
            raise UserError('Select at least one textbook before creating a book invoice.')

        existing = self.book_invoice_ids.filtered(
            lambda move: move.is_enrollment_book_invoice and move.state != 'cancel'
        ).sorted('id')
        if existing:
            invoice = existing[-1]
            return {
                'type': 'ir.actions.act_window',
                'name': 'Book Invoice',
                'res_model': 'account.move',
                'view_mode': 'form',
                'res_id': invoice.id,
                'target': 'current',
            }

        partner = self.student_id._get_or_create_invoice_partner()
        journal = self.env['account.journal'].search([
            ('type', '=', 'sale'), ('company_id', '=', self.env.company.id),
        ], limit=1)
        if not journal:
            raise UserError('Configure a Sales journal in Accounting before creating a book invoice.')

        invoice_lines = []
        for book_line in self.book_line_ids:
            book = book_line.book_id
            if not book.product_tmpl_id:
                book._sync_odoo_products()
            product = book.product_tmpl_id.product_variant_id
            if not product:
                raise UserError('The Odoo product for "%s" is not available.' % book_line.book_name)
            taxes = book.product_tmpl_id.taxes_id.filtered(
                lambda tax: not tax.company_id or tax.company_id == self.env.company
            )
            invoice_lines.append((0, 0, {
                'product_id': product.id,
                'name': '%s (%s)' % (book_line.book_name, dict(book_line._fields['year_level'].selection).get(book_line.year_level, '')),
                'quantity': 1.0,
                # Use the enrollment-time snapshot, not a later catalogue price.
                'price_unit': book_line.price,
                'tax_ids': [(6, 0, taxes.ids)],
            }))

        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'journal_id': journal.id,
            'partner_id': partner.id,
            'company_id': self.env.company.id,
            'currency_id': self.currency_id.id,
            'invoice_date': fields.Date.context_today(self),
            'invoice_origin': self.name,
            'ref': '%s - Textbooks' % self.student_id.student_id,
            'enroll_enrollment_id': self.id,
            'is_enrollment_book_invoice': True,
            'invoice_line_ids': invoice_lines,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': 'Book Invoice',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': invoice.id,
            'target': 'current',
        }

    def action_view_book_invoices(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Book Invoices',
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [
                ('enroll_enrollment_id', '=', self.id),
                ('is_enrollment_book_invoice', '=', True),
            ],
            'context': {'default_move_type': 'out_invoice'},
            'target': 'current',
        }


class AccountMove(models.Model):
    _inherit = 'account.move'

    enroll_enrollment_id = fields.Many2one(
        'enroll.enrollment', string='Enrollment', readonly=True, copy=False,
        index=True, ondelete='set null',
    )
    is_enrollment_book_invoice = fields.Boolean(
        string='Textbook Invoice', readonly=True, copy=False, default=False, index=True,
    )
