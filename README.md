# Odoo

[![Build Status](https://runbot.odoo.com/runbot/badge/flat/1/master.svg)](https://runbot.odoo.com/runbot)
[![Tech Doc](https://img.shields.io/badge/master-docs-875A7B.svg?style=flat&colorA=8F8F8F)](https://www.odoo.com/documentation/master)
[![Help](https://img.shields.io/badge/master-help-875A7B.svg?style=flat&colorA=8F8F8F)](https://www.odoo.com/forum/help-1)
[![Nightly Builds](https://img.shields.io/badge/master-nightly-875A7B.svg?style=flat&colorA=8F8F8F)](https://nightly.odoo.com/)

Odoo is a suite of web based open source business apps.

The main Odoo Apps include an [Open Source CRM](https://www.odoo.com/page/crm),
[Website Builder](https://www.odoo.com/app/website),
[eCommerce](https://www.odoo.com/app/ecommerce),
[Warehouse Management](https://www.odoo.com/app/inventory),
[Project Management](https://www.odoo.com/app/project),
[Billing &amp; Accounting](https://www.odoo.com/app/accounting),
[Point of Sale](https://www.odoo.com/app/point-of-sale-shop),
[Human Resources](https://www.odoo.com/app/employees),
[Marketing](https://www.odoo.com/app/social-marketing),
[Manufacturing](https://www.odoo.com/app/manufacturing),
[...](https://www.odoo.com/)

Odoo Apps can be used as stand-alone applications, but they also integrate seamlessly so you get
a full-featured [Open Source ERP](https://www.odoo.com) when you install several Apps.

## Getting started with Odoo

For a standard installation please follow the [Setup instructions](https://www.odoo.com/documentation/master/administration/install/install.html)
from the documentation.

To learn the software, we recommend the [Odoo eLearning](https://www.odoo.com/slides),
or [Scale-up, the business game](https://www.odoo.com/page/scale-up-business-game).
Developers can start with [the developer tutorials](https://www.odoo.com/documentation/master/developer/howtos.html).

## School management custom modules

This repository includes custom Odoo add-ons in `custom_addons/` for school
administration, academic workflows, and related integrations:

| Module | Purpose |
| --- | --- |
| `school_system` | Core student, teacher, and classroom records, attendance, scoring, and school dashboards. |
| `enroll_system` | Academic terms, majors, enrollment, schedules, student profiles, study holds, and certificates. |
| `custom_calendar` | School calendar events and scheduled Cambodian public-holiday synchronization. |
| `school_academy_suite` | Teacher profiles, assignments, exams, academic workspaces, schedule/calendar integration, and links to Odoo apps. |
| `school_requests` | Student leave requests and school-supply requests, including approval workflows and Purchase integration. |
| `business_overview_dashboard` | Native Odoo Spreadsheet Dashboard for product, invoicing, purchasing, and inventory information linked to the school supplies catalogue. |
| `gonka_livechat` | Optional Gonka AI replies for website Live Chat visitors. |

Add `custom_addons/` to Odoo's `addons_path`, update the Apps list, and install
the modules from the Apps screen. Odoo will install each module's declared
dependencies; the main school workflow builds on `school_system` and
`enroll_system`, with the academy suite and school requests providing
additional features.

## Security

If you believe you have found a security issue, check our [Responsible Disclosure page](https://www.odoo.com/security-report)
for details and get in touch with us via email.
