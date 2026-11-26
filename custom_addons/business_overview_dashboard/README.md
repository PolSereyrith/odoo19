# Product Business Overview (Native Odoo Dashboard)

This addon publishes **Product Business Overview** as a native Odoo Spreadsheet Dashboard.
It does not replace the School System dashboard or register a custom OWL dashboard client action.

The workbook is generated from posted Invoicing records, Purchase records and Inventory quantities
for products linked to the Supplies catalogue through `enroll.major.book`. The workbook is rebuilt
on installation, on module upgrade, and hourly by a scheduled action.

Access is granted to System Administrators and the School Administrator group. The Dashboard
section's group restriction is the visibility boundary; the generated workbook is read-only for
those users.
