from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSchoolSupplyProcurement(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.student_group = cls.env.ref('school_system.group_school_student')
        cls.admin_group = cls.env.ref('school_system.group_school_admin')
        cls.users = cls.env['res.users']
        cls.profiles = cls.env['school.student']
        cls.requests = cls.env['school.supply.request']
        cls.product = cls.env['product.product'].create({
            'name': 'Procurement Test Notebook',
            'purchase_ok': True,
            'sale_ok': False,
        })
        cls.non_purchasable_product = cls.env['product.product'].create({
            'name': 'Non-purchasable Test Item',
            'purchase_ok': False,
            'sale_ok': False,
        })

        cls.student_users = cls.users.create([
            {
                'name': 'Supply Test Student One',
                'login': 'supply-student-one-test',
                'email': 'supply-student-one@example.invalid',
                'company_id': cls.env.company.id,
                'company_ids': [Command.set([cls.env.company.id])],
            },
            {
                'name': 'Supply Test Student Two',
                'login': 'supply-student-two-test',
                'email': 'supply-student-two@example.invalid',
                'company_id': cls.env.company.id,
                'company_ids': [Command.set([cls.env.company.id])],
            },
        ])
        cls.student_group.sudo().write({
            'user_ids': [Command.link(user.id) for user in cls.student_users],
        })
        cls.admin_user = cls.users.create({
            'name': 'Supply Test Administrator',
            'login': 'supply-admin-test',
            'email': 'supply-admin@example.invalid',
            'company_id': cls.env.company.id,
            'company_ids': [Command.set([cls.env.company.id])],
        })
        cls.admin_group.sudo().write({'user_ids': [Command.link(cls.admin_user.id)]})
        cls.students = cls.profiles.with_context(from_enrollment_system=True).create([
            {
                'student_id': 'SUP-TEST-1',
                'name': 'Supply Test Student One',
                'first_name': 'Supply',
                'last_name': 'One',
                'user_id': cls.student_users[0].id,
            },
            {
                'student_id': 'SUP-TEST-2',
                'name': 'Supply Test Student Two',
                'first_name': 'Supply',
                'last_name': 'Two',
                'user_id': cls.student_users[1].id,
            },
        ])
        cls.owned_request = cls.requests.create({
            'student_id': cls.students[0].id,
            'justification': 'Test supplies for the school term.',
            'line_ids': [Command.create({
                'product_id': cls.product.id,
                'quantity': 2,
            })],
        })
        cls.owned_request.sudo().write({'state': 'submitted'})
        cls.other_request = cls.requests.create({
            'student_id': cls.students[1].id,
            'justification': 'Other student supplies.',
            'line_ids': [Command.create({
                'product_id': cls.product.id,
                'quantity': 1,
            })],
        })

    def test_student_record_rule_and_write_guard(self):
        student_request = self.owned_request.with_user(self.student_users[0])
        visible_requests = self.requests.with_user(self.student_users[0]).search([])
        self.assertIn(self.owned_request, visible_requests)
        self.assertNotIn(self.other_request.id, visible_requests.ids)
        with self.assertRaises(AccessError):
            student_request.write({'state': 'approved'})

    def test_student_line_and_product_record_rules(self):
        student = self.student_users[0]
        visible_lines = self.env['school.supply.request.line'].with_user(student).search([])
        self.assertEqual(visible_lines.request_id, self.owned_request)
        products = self.env['product.product'].with_user(student).search([])
        self.assertIn(self.product, products)
        self.assertNotIn(self.non_purchasable_product, products)
        templates = self.env['product.template'].with_user(student).search([])
        self.assertIn(self.product.product_tmpl_id, templates)
        self.assertNotIn(self.non_purchasable_product.product_tmpl_id, templates)

    def test_report_view_exposes_request_line_quantity(self):
        report_row = self.env['school.supply.request.report'].search([
            ('request_id', '=', self.owned_request.id),
        ])
        self.assertEqual(len(report_row), 1)
        self.assertEqual(report_row.quantity, 2)
        self.assertEqual(report_row.product_id, self.product)

    def test_approval_records_metadata_and_queues_email(self):
        request = self.owned_request.with_user(self.admin_user)
        request.action_approve()
        self.assertEqual(request.state, 'approved')
        self.assertEqual(request.approved_by, self.admin_user)
        self.assertTrue(request.approved_at)
        queued_email = self.env['mail.mail'].sudo().search([
            ('email_to', '=', self.student_users[0].email),
            ('subject', 'ilike', request.name),
        ], limit=1)
        self.assertTrue(queued_email)

    def test_report_access_is_limited_to_school_admins(self):
        report = self.env['school.supply.request.report'].with_user(self.student_users[0])
        with self.assertRaises(AccessError):
            report.search([])
        admin_report = self.env['school.supply.request.report'].with_user(self.admin_user)
        self.assertTrue(admin_report.search([]))

    def test_purchase_approval_audit_fields_cannot_be_forged(self):
        purchase_orders = self.env['purchase.order'].with_user(self.admin_user)
        with self.assertRaises(AccessError):
            purchase_orders.browse().write({
                'school_approved_by': self.admin_user.id,
            })
