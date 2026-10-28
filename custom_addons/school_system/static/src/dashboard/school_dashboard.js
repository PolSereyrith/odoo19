
/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

const STATUS_META = [
    { key: "active", label: "Active", color: "#16a34a" },
    { key: "on_hold", label: "On Hold", color: "#f59e0b" },
    { key: "graduated", label: "Graduated", color: "#6366f1" },
    { key: "withdrawn", label: "Withdrawn", color: "#ef4444" },
];

const MONTHS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

const MAX_CHART_RECORDS = 10000;

const ATTENDANCE_META = [
    { key: "present", label: "Present", color: "#16a34a" },
    { key: "absent", label: "Absent", color: "#ef4444" },
    { key: "late", label: "Late", color: "#f59e0b" },
    { key: "excused", label: "Excused", color: "#6366f1" },
];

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

            statusChart: [],
            statusPieStyle: "background: conic-gradient(#e5e7eb 0% 100%)",
            statusTotal: 0,
            statusChartError: null,

            todayAttendanceDate: "",
            todayAttendanceChart: [],
            todayAttendanceTotal: 0,
            todayAttendanceChartError: null,

            classroomChart: [],
            classroomChartError: null,

            monthlyChart: [],
            monthlyPoints: "",
            monthlyGrid: [],
            monthlyMax: 0,
            monthlyChartError: null,

            averageScoreChart: [],
            averageScoreChartError: null,

            gradeChart: [],
            gradeDonutStyle: "conic-gradient(#e5e7eb 0% 100%)",
            gradeTotal: 0,
            gradeChartError: null,

            studentRanking: [],
            studentRankingError: null,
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
        }

        const chartTasks = [
            ["status", () => this.loadStatusChart()],
            ["today attendance", () => this.loadTodayAttendanceChart()],
            ["classroom", () => this.loadClassroomChart()],
            ["monthly", () => this.loadMonthlyChart()],
            ["average score", () => this.loadAverageScoreChart()],
            ["grade distribution", () =>
                this.loadGradeDistributionChart()],
            ["student rankings", () =>
                this.loadStudentRanking()],
        ];

        try {
            const results = await Promise.allSettled(
                chartTasks.map(([, load]) => load())
            );

            results.forEach((result, index) => {
                if (result.status === "rejected") {
                    console.error(
                        `${chartTasks[index][0]} chart loading failed:`,
                        result.reason
                    );
                }
            });
        } catch (error) {
            // Defensive fallback: chart failures should not
            // leave the dashboard loading indicator active.
            console.error("Dashboard chart loading failed:", error);
        } finally {
            this.state.loading = false;
        }
    }

    async loadStatusChart() {
        this.state.statusChartError = null;

        try {
            const counts = await Promise.all(
                STATUS_META.map((item) =>
                    this.orm.searchCount("school.student", [
                        ["status", "=", item.key],
                    ])
                )
            );

            const chart = STATUS_META.map((item, index) => ({
                ...item,
                count: counts[index],
            }));

            const total = chart.reduce(
                (sum, item) => sum + item.count,
                0
            );

            let offset = 0;

            const segments = chart
                .filter((item) => item.count > 0)
                .map((item) => {
                    const start = offset;

                    offset += total
                        ? (item.count / total) * 100
                        : 0;

                    return `${item.color} ${start}% ${offset}%`;
                });

            this.state.statusChart = chart;
            this.state.statusTotal = total;

            this.state.statusPieStyle = total
                ? `background: conic-gradient(${segments.join(", ")})`
                : "background: conic-gradient(#e5e7eb 0% 100%)";
        } catch (error) {
            this.state.statusChartError =
                "Unable to load student status data.";

            throw error;
        }
    }

    async loadTodayAttendanceChart() {
        this.state.todayAttendanceChartError = null;

        try {
            // Build a local date string without converting through UTC,
            // which could otherwise shift the date near midnight.
            const now = new Date();
            const today = [
                now.getFullYear(),
                String(now.getMonth() + 1).padStart(2, "0"),
                String(now.getDate()).padStart(2, "0"),
            ].join("-");

            this.state.todayAttendanceDate = today;

            // Count attendance rows rather than loading every record.
            // Attendance is recorded per shift, so a makeup student can
            // legitimately have one record in more than one shift today.
            const counts = await Promise.all(
                ATTENDANCE_META.map((item) =>
                    this.orm.searchCount("school.attendance", [
                        ["date", "=", today],
                        ["status", "=", item.key],
                    ])
                )
            );

            const chart = ATTENDANCE_META.map((item, index) => ({
                ...item,
                count: counts[index],
                barWidth: 0,
            }));

            const max = Math.max(1, ...chart.map((item) => item.count));

            for (const item of chart) {
                item.barWidth = item.count
                    ? (item.count / max) * 100
                    : 0;
            }

            this.state.todayAttendanceChart = chart;
            this.state.todayAttendanceTotal = chart.reduce(
                (sum, item) => sum + item.count,
                0
            );
        } catch (error) {
            console.error("Today's attendance chart loading failed:", error);
            this.state.todayAttendanceChartError =
                "Unable to load today's attendance data.";
            throw error;
        }
    }

    async loadClassroomChart() {
        this.state.classroomChartError = null;

        try {
            const [classrooms, students] = await Promise.all([
                this.orm.searchRead(
                    "school.classroom",
                    [],
                    ["name"],
                    {
                        limit: MAX_CHART_RECORDS,
                        order: "name asc",
                    }
                ),

                this.orm.searchRead(
                    "school.student",
                    [["class_id", "!=", false]],
                    ["class_id"],
                    {
                        limit: MAX_CHART_RECORDS,
                    }
                ),
            ]);

            const counts = new Map();

            for (const student of students) {
                const classId = student.class_id?.[0];

                if (classId) {
                    counts.set(
                        classId,
                        (counts.get(classId) || 0) + 1
                    );
                }
            }

            const chart = classrooms.map((classroom) => ({
                id: classroom.id,
                name: classroom.name,
                count: counts.get(classroom.id) || 0,
                barHeight: 0,
            }));

            const max = Math.max(
                1,
                ...chart.map((item) => item.count)
            );

            for (const item of chart) {
                item.barHeight = item.count
                    ? Math.max(6, (item.count / max) * 100)
                    : 0;
            }

            this.state.classroomChart = chart;
        } catch (error) {
            this.state.classroomChartError =
                "Unable to load classroom data.";

            throw error;
        }
    }

    async loadMonthlyChart() {
        this.state.monthlyChartError = null;

        try {
            const now = new Date();

            // Current month and the previous 11 months.
            const firstMonth = new Date(
                now.getFullYear(),
                now.getMonth() - 11,
                1
            );

            const domainStart = [
                firstMonth.getFullYear(),
                String(firstMonth.getMonth() + 1).padStart(2, "0"),
                "01",
            ].join("-");

            const records = await this.orm.searchRead(
                "enroll.enrollment",
                [["enrollment_date", ">=", domainStart]],
                ["enrollment_date"],
                {
                    limit: MAX_CHART_RECORDS,
                    order: "enrollment_date asc",
                }
            );

            const monthCounts = new Map();

            for (let offset = 0; offset < 12; offset++) {
                const date = new Date(
                    firstMonth.getFullYear(),
                    firstMonth.getMonth() + offset,
                    1
                );

                const key = [
                    date.getFullYear(),
                    String(date.getMonth() + 1).padStart(2, "0"),
                ].join("-");

                monthCounts.set(key, {
                    key,
                    label: `${MONTHS[date.getMonth()]} ${String(
                        date.getFullYear()
                    ).slice(-2)}`,
                    count: 0,
                });
            }

            for (const record of records) {
                // Avoid timezone shifts when reading date strings.
                const match = /^(\d{4})-(\d{2})-\d{2}$/.exec(
                    record.enrollment_date || ""
                );

                if (!match) {
                    continue;
                }

                const key = `${match[1]}-${match[2]}`;
                const month = monthCounts.get(key);

                if (month) {
                    month.count += 1;
                }
            }

            const chart = Array.from(monthCounts.values());

            const max = Math.max(
                1,
                ...chart.map((item) => item.count)
            );

            // Responsive SVG coordinates.
            const left = 28;
            const right = 572;
            const top = 18;
            const bottom = 160;
            const width = right - left;
            const height = bottom - top;

            const points = chart.map((item, index) => {
                const x =
                    left + (index / (chart.length - 1)) * width;

                const y =
                    bottom - (item.count / max) * height;

                return {
                    ...item,
                    x: Number(x.toFixed(2)),
                    y: Number(y.toFixed(2)),
                };
            });

            this.state.monthlyChart = points;

            this.state.monthlyPoints = points
                .map((point) => `${point.x},${point.y}`)
                .join(" ");

            this.state.monthlyGrid = [0, 0.5, 1].map(
                (fraction) => ({
                    y: Number(
                        (bottom - fraction * height).toFixed(2)
                    ),
                    label: String(Math.round(max * fraction)),
                })
            );

            this.state.monthlyMax = max;
        } catch (error) {
            this.state.monthlyChartError =
                "Unable to load enrollment trend data.";

            throw error;
        }
    }

    async loadAverageScoreChart() {
        this.state.averageScoreChartError = null;

        try {
            const lines = await this.orm.searchRead(
                "school.student.score.line",
                [["score", "!=", false]],
                ["subject_code", "subject_name", "score"],
                {
                    limit: MAX_CHART_RECORDS,
                    order: "subject_name asc",
                }
            );

            const subjects = new Map();

            for (const line of lines) {
                const score = Number(line.score);

                if (!Number.isFinite(score)) {
                    continue;
                }

                const code = line.subject_code || "";
                const name = line.subject_name || "Unnamed subject";
                const key = `${code}::${name}`;

                if (!subjects.has(key)) {
                    subjects.set(key, {
                        key,
                        code,
                        name,
                        total: 0,
                        count: 0,
                        average: 0,
                        barWidth: 0,
                    });
                }

                const subject = subjects.get(key);

                subject.total += score;
                subject.count += 1;
            }

            const chart = Array.from(subjects.values()).map(
                (subject) => ({
                    ...subject,
                    average: subject.total / subject.count,
                })
            );

            // Scores use a 0–100 scale.
            for (const subject of chart) {
                subject.barWidth = Math.max(
                    0,
                    Math.min(100, subject.average)
                );
            }

            this.state.averageScoreChart = chart;
        } catch (error) {
            this.state.averageScoreChartError =
                "Unable to load average scores by subject.";

            throw error;
        }
    }

    async loadGradeDistributionChart() {
        this.state.gradeChartError = null;

        const gradeMeta = [
            { key: "A", label: "Grade A", color: "#16a34a" },
            { key: "B", label: "Grade B", color: "#65a30d" },
            { key: "C", label: "Grade C", color: "#f59e0b" },
            { key: "D", label: "Grade D", color: "#f97316" },
            { key: "F", label: "Grade F", color: "#ef4444" },
        ];

        try {
            const lines = await this.orm.searchRead(
                "school.student.score.line",
                [["grade", "!=", false]],
                ["grade"],
                {
                    limit: MAX_CHART_RECORDS,
                }
            );

            const counts = new Map(
                gradeMeta.map((item) => [item.key, 0])
            );

            for (const line of lines) {
                const grade = String(line.grade || "")
                    .trim()
                    .toUpperCase();

                if (counts.has(grade)) {
                    counts.set(
                        grade,
                        counts.get(grade) + 1
                    );
                }
            }

            const chart = gradeMeta.map((item) => ({
                ...item,
                count: counts.get(item.key),
            }));

            const total = chart.reduce(
                (sum, item) => sum + item.count,
                0
            );

            let offset = 0;

            const segments = chart
                .filter((item) => item.count > 0)
                .map((item) => {
                    const start = offset;

                    offset += total
                        ? (item.count / total) * 100
                        : 0;

                    return `${item.color} ${start}% ${offset}%`;
                });

            this.state.gradeChart = chart;
            this.state.gradeTotal = total;

            this.state.gradeDonutStyle = total
                ? `conic-gradient(${segments.join(", ")})`
                : "conic-gradient(#e5e7eb 0% 100%)";
        } catch (error) {
            this.state.gradeChartError =
                "Unable to load grade distribution.";

            throw error;
        }
    }


    async loadStudentRanking() {
        this.state.studentRankingError = null;

        try {
            // Read score lines and their parent score records.
            const [scoreLines, scoreRecords, students] =
                await Promise.all([
                    this.orm.searchRead(
                        "school.student.score.line",
                        [],
                        ["score_id", "score", "subject_code", "is_makeup"],
                        {
                            limit: MAX_CHART_RECORDS,
                            order: "id asc",
                        }
                    ),

                    this.orm.searchRead(
                        "school.student.score",
                        [],
                        ["student_id"],
                        {
                            limit: MAX_CHART_RECORDS,
                        }
                    ),

                    this.orm.searchRead(
                        "school.student",
                        [],
                        ["student_id", "name"],
                        {
                            limit: MAX_CHART_RECORDS,
                        }
                    ),
                ]);

            // Map each parent score record to its student.
            const scoreOwnerById = new Map();

            for (const record of scoreRecords) {
                const studentId = record.student_id?.[0];

                if (studentId) {
                    scoreOwnerById.set(record.id, studentId);
                }
            }

            // Map student database IDs to display information.
            const studentById = new Map();

            for (const student of students) {
                studentById.set(student.id, {
                    id: student.id,
                    studentCode: student.student_id || "",
                    name: student.name || "Unnamed student",
                });
            }

            // Keep one effective score per subject code per student.
            // A makeup attempt replaces the regular attempt for the same subject,
            // matching the effective-subject logic used by the Scores form.
            const effectiveByStudent = new Map();

            for (const line of scoreLines) {
                // Keep valid zero scores; ignore missing or non-numeric values.
                if (
                    line.score === false ||
                    line.score === null ||
                    line.score === undefined ||
                    line.score === ""
                ) {
                    continue;
                }

                const score = Number(line.score);
                if (!Number.isFinite(score)) {
                    continue;
                }

                const scoreRecordId = line.score_id?.[0];
                const studentId = scoreOwnerById.get(scoreRecordId);
                if (!studentId || !studentById.has(studentId)) {
                    continue;
                }

                const subjectCode = (line.subject_code || "").trim();
                // Without a subject code, don't merge unrelated score lines.
                const subjectKey = subjectCode || `line:${line.id}`;
                if (!effectiveByStudent.has(studentId)) {
                    effectiveByStudent.set(studentId, new Map());
                }

                const subjects = effectiveByStudent.get(studentId);
                const candidate = {
                    score,
                    isMakeup: line.is_makeup === true,
                    lineId: line.id || 0,
                };
                const previous = subjects.get(subjectKey);

                // Prefer a makeup score over a regular score for the same
                // subject; if both are the same type, use the newest line.
                if (
                    !previous ||
                    (candidate.isMakeup && !previous.isMakeup) ||
                    (candidate.isMakeup === previous.isMakeup &&
                        candidate.lineId > previous.lineId)
                ) {
                    subjects.set(subjectKey, candidate);
                }
            }

            // Average and subject count are both based on distinct subjects.
            const ranking = [];
            for (const [studentId, subjects] of effectiveByStudent) {
                if (!subjects.size) {
                    continue;
                }

                const total = Array.from(subjects.values()).reduce(
                    (sum, item) => sum + item.score,
                    0
                );
                const student = studentById.get(studentId);
                ranking.push({
                    ...student,
                    average: total / subjects.size,
                    subjectCount: subjects.size,
                });
            }

            // Highest average first; break ties by student name.
            ranking.sort((a, b) => {
                if (b.average !== a.average) {
                    return b.average - a.average;
                }

                return a.name.localeCompare(b.name);
            });

            // Display only the top 10.
            this.state.studentRanking = ranking
                .slice(0, 10)
                .map((student, index) => ({
                    ...student,
                    rank: index + 1,
                }));
        } catch (error) {
            console.error(
                "Student ranking loading failed:",
                error
            );

            this.state.studentRankingError =
                "Unable to load student rankings.";

            throw error;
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

    openTodayAttendance() {
        const today = this.state.todayAttendanceDate;
        return this.openRecords(
            "school.attendance",
            "Today's Attendance",
            today ? [["date", "=", today]] : []
        );
    }

    openAttendanceStatus(status) {
        const today = this.state.todayAttendanceDate;
        const domain = [["status", "=", status]];

        if (today) {
            domain.push(["date", "=", today]);
        }

        const labels = {
            present: "Present",
            absent: "Absent",
            late: "Late",
            excused: "Excused",
        };

        return this.openRecords(
            "school.attendance",
            `${labels[status] || status} Attendance Today`,
            domain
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

    openClassroom(classroomId) {
        return this.openRecords(
            "school.student",
            "Students in Classroom",
            [["class_id", "=", classroomId]]
        );
    }

    openStatus(status) {
        return this.openRecords(
            "school.student",
            `${this.statusLabel(status)} Students`,
            [["status", "=", status]]
        );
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



