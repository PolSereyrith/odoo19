/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

class SchoolDashboard extends Component {
    static template = "school_system.SchoolDashboard";

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");

        this.state = useState({
            loading: true,
            error: null,
            stats: {
                students: 0,
                active: 0,
                onHold: 0,
                teachers: 0,
                classrooms: 0,
            },
            recentStudents: [],
        });

        onWillStart(() => this.loadDashboard());
    }

    async loadDashboard() {
        this.state.loading = true;
        this.state.error = null;

        try {
            const [
                students,
                active,
                onHold,
                teachers,
                classrooms,
                recentStudents,
            ] = await Promise.all([
                this.orm.searchCount("school.student", []),
                this.orm.searchCount("school.student", [
                    ["status", "=", "active"],
                ]),
                this.orm.searchCount("school.student", [
                    ["status", "=", "on_hold"],
                ]),
                this.orm.searchCount("school.teacher", []),
                this.orm.searchCount("school.classroom", []),
                this.orm.searchRead(
                    "school.student",
                    [],
                    ["student_id", "name", "class_id", "status"],
                    {
                        limit: 8,
                        order: "id desc",
                    }
                ),
            ]);

            Object.assign(this.state.stats, {
                students,
                active,
                onHold,
                teachers,
                classrooms,
            });

            this.state.recentStudents = recentStudents;
        } catch (error) {
            console.error("School dashboard loading failed:", error);
            this.state.error =
                error.message || "Unable to load dashboard data.";
        } finally {
            this.state.loading = false;
        }
    }

    openRecords(model, name, domain = []) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            name,
            res_model: model,
            views: [[false, "list"], [false, "form"]],
            domain,
            target: "current",
        });
    }

    openStudents() {
        return this.openRecords("school.student", "Students");
    }

    openActiveStudents() {
        return this.openRecords(
            "school.student",
            "Active Students",
            [["status", "=", "active"]]
        );
    }

    openStudentsOnHold() {
        return this.openRecords(
            "school.student",
            "Students on Hold",
            [["status", "=", "on_hold"]]
        );
    }

    openTeachers() {
        return this.openRecords("school.teacher", "Teachers");
    }

    openClassrooms() {
        return this.openRecords("school.classroom", "Classrooms");
    }

    openScores() {
        return this.openRecords("school.student.score", "Scores");
    }

    statusLabel(status) {
        const labels = {
            active: "Active",
            on_hold: "On Hold",
            graduated: "Graduated",
            withdrawn: "Withdrawn",
        };

        return labels[status] || status || "Unknown";
    }
}

registry.category("actions").add(
    "school_system.dashboard",
    SchoolDashboard
);

