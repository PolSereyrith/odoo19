def migrate(cr, version):
    """Preserve the historical Paid inference for existing enrollments.

    New enrollments must be explicitly confirmed by an administrator.
    Existing approved/enrolled/completed records with a payment method were
    treated as paid before this change, so retain that interpretation.
    """
    cr.execute(
        """
        UPDATE enroll_enrollment
           SET payment_confirmed = TRUE,
               payment_confirmed_at = COALESCE(write_date, create_date, NOW())
         WHERE status IN ('approved', 'enrolled', 'completed')
           AND payment_method IS NOT NULL
           AND payment_confirmed IS NOT TRUE
        """
    )
