/** @odoo-module **/

import { CalendarController } from "@web/views/calendar/calendar_controller";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { onMounted, onWillUnmount } from "@odoo/owl";

patch(CalendarController.prototype, {
    setup() {
        super.setup(...arguments);
        this.holidaySidebarOrm = useService("orm");
        this.holidaySidebarObserver = null;
        this.holidaySidebarRequest = 0;
        this.holidaySidebarRefreshTimer = null;

        onMounted(() => {
            this._startHolidaySidebar();
        });
        onWillUnmount(() => {
            this.holidaySidebarObserver?.disconnect();
            if (this.holidaySidebarRefreshTimer) {
                clearInterval(this.holidaySidebarRefreshTimer);
            }
        });
    },

    _startHolidaySidebar() {
        const install = () => {
            const sidebar = document.querySelector(".o_calendar_sidebar_container .o_calendar_sidebar");
            const picker = sidebar?.querySelector(":scope > .o_datetime_picker");
            if (!sidebar || !picker) {
                return;
            }
            let panel = sidebar.querySelector(":scope > .o_custom_holiday_panel");
            if (!panel) {
                panel = document.createElement("section");
                panel.className = "o_custom_holiday_panel";
                panel.setAttribute("aria-live", "polite");
                picker.insertAdjacentElement("afterend", panel);
            }
            const monthLabel = picker.querySelector(".o_datetime_picker_header .o_header_part")?.textContent?.trim();
            if (monthLabel && panel.dataset.monthLabel !== monthLabel) {
                panel.dataset.monthLabel = monthLabel;
                this._loadHolidaySidebarMonth(panel, monthLabel);
            }
            if (monthLabel && sidebar.dataset.holidayDotMonth !== monthLabel) {
                sidebar.dataset.holidayDotMonth = monthLabel;
                this._loadMiniCalendarHolidayDots(picker, monthLabel);
            }
        };

        install();
        this.holidaySidebarObserver = new MutationObserver(() => install());
        this.holidaySidebarObserver.observe(document.body, { childList: true, subtree: true, characterData: true });
        // Fallback for month header changes that do not trigger the observed subtree.
        this.holidaySidebarRefreshTimer = setInterval(install, 1000);
    },


    async _loadMiniCalendarHolidayDots(picker, monthLabel) {
        const parsed = new Date(`${monthLabel} 1`);
        if (Number.isNaN(parsed.getTime())) {
            return;
        }
        const year = parsed.getFullYear();
        const month = parsed.getMonth();
        const start = `${year}-${String(month + 1).padStart(2, "0")}-01 00:00:00`;
        const nextMonth = new Date(year, month + 1, 1);
        const end = `${nextMonth.getFullYear()}-${String(nextMonth.getMonth() + 1).padStart(2, "0")}-01 00:00:00`;
        try {
            const holidays = await this.holidaySidebarOrm.searchRead(
                "custom.calendar.event",
                [
                    ["is_public_holiday", "=", true],
                    ["active", "=", true],
                    ["start_date", ">=", start],
                    ["start_date", "<", end],
                ],
                ["start_date", "name"],
                { order: "start_date asc", limit: 100 }
            );
            if (!picker.isConnected) {
                return;
            }
            const holidayDates = new Set(holidays.map((holiday) => holiday.start_date.slice(0, 10)));
            const dateCells = picker.querySelectorAll(
                ".o_date_item, button, [role='button'], [data-date], [datetime]"
            );
            for (const cell of dateCells) {
                cell.classList.remove("o_custom_public_holiday_date");
                cell.removeAttribute("data-public-holiday-name");
                const attrs = [
                    cell.getAttribute("data-date"),
                    cell.getAttribute("datetime"),
                    cell.getAttribute("aria-label"),
                    cell.getAttribute("title"),
                ].filter(Boolean);
                let isoDate = null;
                for (const value of attrs) {
                    const match = value.match(/(\d{4})-(\d{2})-(\d{2})/);
                    if (match) {
                        isoDate = `${match[1]}-${match[2]}-${match[3]}`;
                        break;
                    }
                }
                // Odoo versions that expose only the day number are handled for
                // dates belonging to the displayed month; adjacent-month cells
                // are left untouched unless they expose their full date.
                if (!isoDate) {
                    const dayText = cell.querySelector(".o_date_item_number, .o_day, span")?.textContent?.trim()
                        || cell.textContent?.trim();
                    const day = Number(dayText);
                    const looksLikeDateCell = cell.matches(".o_date_item")
                        || cell.classList.contains("o_date_item")
                        || cell.closest(".o_date_item");
                    if (looksLikeDateCell && Number.isInteger(day) && day >= 1 && day <= 31) {
                        isoDate = `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
                    }
                }
                if (isoDate && holidayDates.has(isoDate)) {
                    const holiday = holidays.find((item) => item.start_date.slice(0, 10) === isoDate);
                    cell.classList.add("o_custom_public_holiday_date");
                    if (holiday?.name) {
                        cell.setAttribute("data-public-holiday-name", holiday.name);
                        cell.setAttribute("title", holiday.name);
                    }
                }
            }
        } catch (error) {
            console.warn("Could not mark public holidays in the mini calendar", error);
        }
    },
    async _loadHolidaySidebarMonth(panel, monthLabel) {
        const parsed = new Date(`${monthLabel} 1`);
        if (Number.isNaN(parsed.getTime())) {
            panel.replaceChildren();
            return;
        }
        const year = parsed.getFullYear();
        const month = parsed.getMonth();
        const start = `${year}-${String(month + 1).padStart(2, "0")}-01 00:00:00`;
        const nextMonth = new Date(year, month + 1, 1);
        const end = `${nextMonth.getFullYear()}-${String(nextMonth.getMonth() + 1).padStart(2, "0")}-01 00:00:00`;
        const requestId = ++this.holidaySidebarRequest;

        panel.replaceChildren();
        const heading = document.createElement("div");
        heading.className = "o_custom_holiday_panel_heading";
        const title = document.createElement("span");
        title.textContent = "Public Holidays";
        const count = document.createElement("span");
        count.className = "o_custom_holiday_count";
        count.textContent = "…";
        heading.append(title, count);
        const subheading = document.createElement("div");
        subheading.className = "o_custom_holiday_month";
        subheading.textContent = monthLabel;
        const list = document.createElement("div");
        list.className = "o_custom_holiday_list";
        panel.append(heading, subheading, list);

        try {
            const holidays = await this.holidaySidebarOrm.searchRead(
                "custom.calendar.event",
                [
                    ["is_public_holiday", "=", true],
                    ["active", "=", true],
                    ["start_date", ">=", start],
                    ["start_date", "<", end],
                ],
                ["name", "start_date", "all_day"],
                { order: "start_date asc", limit: 100 }
            );
            if (requestId !== this.holidaySidebarRequest || !panel.isConnected) {
                return;
            }
            count.textContent = String(holidays.length);
            if (!holidays.length) {
                const empty = document.createElement("div");
                empty.className = "o_custom_holiday_empty";
                empty.textContent = "No public holidays this month.";
                list.append(empty);
                return;
            }
            for (const holiday of holidays) {
                const row = document.createElement("div");
                row.className = "o_custom_holiday_item";
                const dateBadge = document.createElement("div");
                dateBadge.className = "o_custom_holiday_date";
                const dateValue = new Date(`${holiday.start_date.replace(" ", "T")}Z`);
                const monthText = document.createElement("span");
                monthText.textContent = dateValue.toLocaleDateString(undefined, { month: "short", timeZone: "UTC" }).toUpperCase();
                const dayText = document.createElement("strong");
                dayText.textContent = String(dateValue.getUTCDate());
                dateBadge.append(monthText, dayText);
                const details = document.createElement("div");
                details.className = "o_custom_holiday_details";
                const name = document.createElement("div");
                name.className = "o_custom_holiday_name";
                name.textContent = holiday.name || "Public Holiday";
                const day = document.createElement("div");
                day.className = "o_custom_holiday_day";
                day.textContent = dateValue.toLocaleDateString(undefined, { weekday: "long", timeZone: "UTC" }) + " · All day";
                details.append(name, day);
                row.append(dateBadge, details);
                list.append(row);
            }
        } catch (error) {
            if (requestId !== this.holidaySidebarRequest || !panel.isConnected) {
                return;
            }
            count.textContent = "!";
            const message = document.createElement("div");
            message.className = "o_custom_holiday_empty";
            message.textContent = "Unable to load holidays. Check calendar access rights.";
            list.append(message);
            console.warn("Could not load calendar sidebar holidays", error);
        }
    },
});
