# School requests and procurement

The module connects a student's supply request to Odoo Purchase while leaving
quotation, order confirmation, stock receipt, and vendor billing in their
native Odoo applications. It also provides a printable request, an analysis
view, and an XLSX export.

## Procurement workflow

1. A student creates a draft request with a reason and one or more purchasable
   products. The student can edit or cancel only their own draft/pending request.
2. The student submits it. The administrator reviews the lines and approves or
   rejects it. Approval requires a student email address and queues an approval
   email; the approver and timestamp are recorded.
3. An administrator selects a supplier and creates a draft RFQ. The request
   reference is carried to the native purchase order. The RFQ remains subject
   to standard Purchase permissions and approval thresholds.
4. The buyer sends the RFQ to the supplier, confirms the PO, and validates the
   incoming receipt in Inventory. For stockable products, validating the
   receipt updates on-hand inventory; service/consumable products follow their
   configured product and receipt policies.
5. The buyer creates a vendor bill from the PO, checks vendor, quantities,
   taxes, and due date, then posts it in Accounting. Payment reconciliation
   follows the company's normal accounting process.

The school approval fields on a PO are an audit trail for a school supply
request linked to that order. They do not replace Odoo's native purchase
approval controls. Confirmation through Odoo's `button_approve` records the
approver, time, and source request.

## Purchase and Inventory accounting notes

- An RFQ is a draft commercial document; confirming it creates a purchase
  order. The order can create an incoming receipt according to product routes
  and warehouse configuration.
- Validating a receipt updates stock quantities. Automated valuation and
  interim stock accounting depend on product category, costing method,
  valuation mode, and installed localization.
- A vendor bill is an Accounting journal entry (`account.move`) in the
  purchase journal, with payable, expense/stock-interim, tax, and analytic
  lines as configured. Posting the bill—not merely creating the PO—recognizes
  the payable and accounting entries.
- A journal defines the accounting document sequence and default accounts.
  Reconciliation links payments to receivables/payables; it does not itself
  create the original vendor bill.

## Odoo ORM patterns in this project

`_name` defines a new model and its own database table, such as
`school.supply.request`. `_inherit` extends an existing model in-place, such as
the `purchase.order` and `res.partner` extensions in `models/supply_request.py`;
it does not create a replacement model or table.

The supply request illustrates `Char`, `Date`, `Float`, `Selection`,
`Many2one`, `One2many`, stored related fields, SQL constraints, and ORM
`create()`/`write()` overrides. Other project models demonstrate
`@api.depends`, `@api.constrains`, `@api.onchange`, state/statusbar workflows,
form notebook pages, list decorations/optional columns/default ordering,
search filters/grouping, access-control lists, groups, and record rules.
The XML under `views/` includes comments describing the purpose of the custom
procurement views.

## Reports and security

- **PDF:** use Print → Supplies Request on an individual request. The QWeb
  template is `report/supply_request_report.xml`.
- **Pivot/graph:** administrators can open Academic Management → Supplies
  Request Analysis and group requested quantities by month, product, class,
  student, or status. The read-only SQL view is
  `school.supply.request.report` (`_auto = False`).
- **XLSX:** select analysis rows and choose Export Selected to XLSX. The
  authenticated controller re-searches the selected SQL-view rows through
  the current user's ORM environment and rejects inaccessible IDs.
- **Access:** students see only their own requests and lines. Administrators
  manage requests and analysis within allowed companies. The Python guards
  also restrict state transitions and editable fields; record rules are not
  treated as a substitute for workflow validation.
- **Supplier data:** `res.partner` gains a school supplier code, category, and
  review date. The purchase-order form displays the source request and school
  approval audit fields.

## Verification

Run the module's transaction tests from an Odoo test database, for example:

```text
odoo-bin --stop-after-init -d <test_database> -i school_requests --test-tags /school_requests
```

The tests cover student request isolation and write restrictions, report-view
data, report ACLs, and approval email/audit metadata.
