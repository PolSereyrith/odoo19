import json
import logging
import re
from datetime import date, datetime, time, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

_logger = logging.getLogger(__name__)


class CustomCalendarEvent(models.Model):
    _name = "custom.calendar.event"
    _description = "Calendar Event"
    _order = "start_date, name, id"

    name = fields.Char(string="Title", required=True, index=True)
    start_date = fields.Datetime(
        string="Start",
        required=True,
        default=fields.Datetime.now,
        index=True,
    )
    stop_date = fields.Datetime(
        string="End",
        required=True,
        default=lambda self: fields.Datetime.now() + timedelta(hours=1),
    )
    all_day = fields.Boolean(string="All Day", default=False)
    location = fields.Char(string="Location")
    description = fields.Text(string="Description")

    category = fields.Selection([
        ("meeting", "Meeting"),
        ("personal", "Personal"),
        ("school", "School"),
        ("holiday", "Public Holiday"),
        ("other", "Other"),
    ], string="Category", default="other", required=True)

    color = fields.Integer(string="Color Index", default=1)

    is_public_holiday = fields.Boolean(
        string="Public Holiday",
        default=False,
        readonly=True,
        index=True,
    )
    holiday_country = fields.Char(string="Holiday Country Code", readonly=True)
    holiday_year = fields.Integer(
        string="Holiday Year",
        readonly=True,
        index=True,
    )
    holiday_external_id = fields.Char(
        string="External Holiday ID",
        readonly=True,
        copy=False,
        index=True,
    )
    holiday_manual_override = fields.Boolean(
        string="Keep Manual Correction",
        default=False,
        copy=False,
        help="When enabled, automatic Cambodian holiday synchronization will preserve this event's manually corrected title and dates.",
    )
    active = fields.Boolean(default=True)

    _holiday_external_id_unique = models.Constraint(
        "unique(holiday_external_id)",
        "This imported holiday already exists.",
    )

    def write(self, vals):
        vals = dict(vals)
        if not self.env.context.get("skip_holiday_manual_override") and {
            "name", "start_date", "stop_date"
        }.intersection(vals):
            if self.filtered("is_public_holiday"):
                vals.setdefault("holiday_manual_override", True)
        return super().write(vals)

    @api.constrains("start_date", "stop_date")
    def _check_event_dates(self):
        for event in self:
            if (
                event.start_date
                and event.stop_date
                and event.stop_date < event.start_date
            ):
                raise ValidationError(
                    _("The end date cannot be earlier than the start date.")
                )

    @api.model
    def _fetch_public_holidays(self, year):
        url = (
            f"https://date.nager.at/api/v3/PublicHolidays/"
            f"{int(year)}/KH"
        )
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "Odoo-Custom-Calendar/19.0",
            },
        )

        try:
            with urlopen(request, timeout=20) as response:
                if response.status != 200:
                    raise UserError(
                        _("Holiday service returned HTTP %s.")
                        % response.status
                    )
                payload = json.loads(
                    response.read().decode("utf-8")
                )
        except HTTPError as exc:
            _logger.exception("Holiday API HTTP error")
            raise UserError(
                _("Holiday service returned HTTP %s.") % exc.code
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            _logger.exception("Could not contact holiday service")
            raise UserError(
                _("Could not contact the holiday service: %s") % str(exc)
            ) from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise UserError(
                _("The holiday service returned invalid data.")
            ) from exc

        if not isinstance(payload, list):
            raise UserError(
                _("The holiday service returned an unexpected format.")
            )

        return payload

    @api.model
    def _english_holiday_title(self, holiday, holiday_date):
        api_name = (holiday.get("name") or "").strip()

        # Reject Khmer text and use the API's English name when available.
        if api_name and not re.search(r"[\u1780-\u17FF]", api_name):
            if re.search(r"[A-Za-z]", api_name):
                return api_name

        known_holidays = {
            (1, 1): "International New Year's Day",
            (3, 8): "International Women's Day",
            (5, 1): "International Labour Day",
            (6, 18): "Queen Mother's Birthday",
            (9, 24): "Constitution Day",
            (10, 15): "Commemoration Day of King Father",
            (10, 29): "Coronation Day",
            (11, 9): "Independence Day",
        }

        return known_holidays.get(
            (holiday_date.month, holiday_date.day),
            "Cambodian Public Holiday - "
            + holiday_date.strftime("%B %d"),
        )

    @api.model
    def _sync_cambodian_holidays(self, year=None):
        year = int(year or fields.Date.today().year)
        holidays = self._fetch_public_holidays(year)
        Event = self.sudo()

        for holiday in holidays:
            try:
                holiday_date = date.fromisoformat(holiday["date"])
            except (KeyError, TypeError, ValueError):
                _logger.warning(
                    "Skipping holiday with invalid date: %s",
                    holiday,
                )
                continue

            english_name = self._english_holiday_title(
                holiday,
                holiday_date,
            )

            external_id = f"KH:{holiday_date.isoformat()}"

            # Keep the event within one calendar day.
            start_dt = datetime.combine(holiday_date, time.min)
            stop_dt = datetime.combine(
                holiday_date + timedelta(days=1),
                time.min,
            )

            day_start = fields.Datetime.to_string(start_dt)
            day_end = fields.Datetime.to_string(stop_dt)

            values = {
                "name": english_name,
                "start_date": day_start,
                "stop_date": day_end,
                "all_day": True,
                "description": english_name,
                "category": "holiday",
                "is_public_holiday": True,
                "holiday_country": "KH",
                "holiday_year": year,
                "holiday_external_id": external_id,
                "active": True,
            }

            existing = Event.search(
                [("holiday_external_id", "=", external_id)],
                limit=1,
            )

            # Migrate records created by older versions.
            if not existing:
                existing = Event.search([
                    ("is_public_holiday", "=", True),
                    ("holiday_country", "=", "KH"),
                    ("start_date", ">=", day_start),
                    ("start_date", "<", fields.Datetime.to_string(
                        datetime.combine(
                            holiday_date + timedelta(days=1),
                            time.min,
                        )
                    )),
                ], limit=1)

            if existing:
                if existing.holiday_manual_override:
                    # Preserve administrator-approved local corrections across
                    # daily API refreshes while retaining the external ID.
                    continue
                existing.with_context(skip_holiday_manual_override=True).write(values)
            else:
                Event.create(values)

        _logger.info(
            "Cambodian holiday sync finished for %s; received %s records.",
            year,
            len(holidays),
        )

        return len(holidays)

    @api.model
    def _cron_sync_cambodian_holidays(self):
        current_year = fields.Date.today().year

        for year in (current_year, current_year + 1):
            try:
                self._sync_cambodian_holidays(year)
            except UserError:
                _logger.exception(
                    "Cambodian holiday sync failed for year %s",
                    year,
                )

        return True

    def action_sync_cambodian_holidays(self):
        if not (
            self.env.user.has_group("base.group_system")
            or self.env.user.has_group("school_system.group_school_admin")
        ):
            raise AccessError(_("Only school administrators can synchronize Cambodian public holidays."))
        current_year = fields.Date.today().year

        count_current = self._sync_cambodian_holidays(current_year)
        count_next = self._sync_cambodian_holidays(current_year + 1)

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Holiday Sync"),
                "message": _(
                    "Sync completed. Received %s records for this year "
                    "and %s for next year."
                ) % (count_current, count_next),
                "type": "success",
                "sticky": False,
            },
        }
