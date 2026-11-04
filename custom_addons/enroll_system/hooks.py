"""Post-install data migrations for Enrollment System."""
import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Migrate legacy records only after every dependent table is available.

    Model ``init()`` methods run while Odoo is still creating tables. Cross-model
    SQL from those methods can therefore target tables that do not exist yet on
    a fresh installation. This hook runs after model initialization and XML data.
    All operations are idempotent so rerunning the hook manually is safe.
    """
    cr = env.cr
    cr.execute("""
        SELECT
            to_regclass('enroll_student') IS NOT NULL,
            to_regclass('enroll_enrollment') IS NOT NULL,
            to_regclass('enroll_subject') IS NOT NULL,
            to_regclass('enroll_major') IS NOT NULL,
            to_regclass('enroll_term') IS NOT NULL,
            to_regclass('enroll_enrollment_line') IS NOT NULL,
            to_regclass('school_student') IS NOT NULL,
            to_regclass('school_student_subject') IS NOT NULL,
            to_regclass('school_teacher') IS NOT NULL,
            to_regclass('enroll_schedule_slot') IS NOT NULL
    """)
    tables = cr.fetchone()
    required = tables[:6] + tables[6:8]
    if not all(required):
        _logger.warning(
            "Enrollment System post-install migration skipped: required tables are missing: %s",
            tables,
        )
        return

    Subject = env['enroll.subject'].sudo()
    Major = env['enroll.major'].sudo()

    # 1. Preserve existing pre-Major subjects by placing them into a clearly
    #    labeled legacy Major based on their existing academic year.
    year_labels = {'1': 'Year 1', '2': 'Year 2', '3': 'Year 3', '4': 'Year 4'}
    for year, label in year_labels.items():
        unassigned = Subject.search([
            ('major_id', '=', False),
            ('year_level', '=', year),
        ])
        if not unassigned:
            continue
        code = 'LEGACY-Y%s' % year
        major = Major.search([('code', '=', code)], limit=1)
        if not major:
            major = Major.create({
                'name': 'Legacy Major - %s' % label,
                'code': code,
                'price': 0.0,
                'duration_years': 4,
                'active': True,
                'description': (
                    'Migration group for subjects created before the Major catalogue. '
                    'Review and reassign these subjects to the correct Major.'
                ),
            })
        unassigned.write({'major_id': major.id})

    # 2. Backfill each legacy enrollment's Major when all of its subject lines
    #    belong to the same Major. Fall back to the matching Legacy Major.
    cr.execute("""
        UPDATE enroll_enrollment AS enrollment
           SET major_id = source.major_id
          FROM (
                SELECT line.enrollment_id, MIN(subject.major_id) AS major_id
                  FROM enroll_enrollment_line AS line
                  JOIN enroll_subject AS subject ON subject.id = line.subject_id
                 WHERE subject.major_id IS NOT NULL
                 GROUP BY line.enrollment_id
                HAVING COUNT(DISTINCT subject.major_id) = 1
               ) AS source
         WHERE enrollment.id = source.enrollment_id
           AND enrollment.major_id IS NULL
    """)
    cr.execute("""
        UPDATE enroll_enrollment AS enrollment
           SET major_id = major.id
          FROM enroll_term AS term, enroll_major AS major
         WHERE enrollment.term_id = term.id
           AND major.code = 'LEGACY-Y' || term.year_level
           AND enrollment.major_id IS NULL
    """)

    # 3. Backfill makeup markers on School System subject snapshots.
    cr.execute("""
        UPDATE school_student_subject AS subject
           SET is_makeup = enrollment.is_makeup
          FROM enroll_enrollment AS enrollment
         WHERE subject.enrollment_id = enrollment.id
           AND subject.is_makeup IS DISTINCT FROM enrollment.is_makeup
    """)

    # 4. Preserve first regular enrolled classroom and sync current classroom
    #    from the linked School System student record.
    cr.execute("""
        UPDATE enroll_student AS student
           SET original_class_id = first_enrollment.class_id
          FROM (
                SELECT DISTINCT ON (student_id)
                       student_id, class_id
                  FROM enroll_enrollment
                 WHERE COALESCE(is_makeup, FALSE) = FALSE
                   AND status IN ('approved', 'enrolled', 'completed')
                   AND class_id IS NOT NULL
                 ORDER BY student_id, enrollment_date ASC, id ASC
               ) AS first_enrollment
         WHERE student.id = first_enrollment.student_id
           AND student.original_class_id IS NULL
    """)
    cr.execute("""
        UPDATE enroll_student AS enrollment_student
           SET current_class_id = school_student.class_id
          FROM school_student
         WHERE school_student.enrollment_student_id = enrollment_student.id
           AND enrollment_student.current_class_id IS DISTINCT FROM school_student.class_id
    """)

    # 5. Migrate legacy comma/semicolon-separated teacher specialization text
    #    into the normalized Many2many subject relation.
    if tables[8]:
        Teacher = env['school.teacher'].sudo()
        for teacher in Teacher.search([
            ('subject', '!=', False),
            ('specialization_subject_ids', '=', False),
        ]):
            labels = [
                value.strip()
                for value in (teacher.subject or '').replace(';', ',').split(',')
                if value.strip()
            ]
            matched = Subject.browse()
            for label in labels:
                subject = Subject.search([
                    ('name', '=ilike', label), ('active', '=', True),
                ], limit=1)
                if not subject:
                    subject = Subject.search([
                        ('code', '=ilike', label), ('active', '=', True),
                    ], limit=1)
                matched |= subject
            if matched:
                teacher.with_context(skip_specialization_validation=True).write({
                    'specialization_subject_ids': [(6, 0, matched.ids)],
                })

    # 6. Carry an existing classroom's coordinator into its timetable slots
    #    without replacing teachers already assigned per subject.
    if tables[9]:
        cr.execute("""
            UPDATE enroll_schedule_slot AS slot
               SET teacher_id = classroom.teacher_id
              FROM enroll_schedule AS schedule
              JOIN school_classroom AS classroom ON classroom.id = schedule.classroom_id
             WHERE slot.schedule_id = schedule.id
               AND slot.teacher_id IS NULL
               AND classroom.teacher_id IS NOT NULL
        """)

    _logger.info("Enrollment System post-install data migration completed.")
