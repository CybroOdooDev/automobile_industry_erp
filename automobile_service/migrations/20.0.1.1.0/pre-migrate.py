# -*- coding: utf-8 -*-


def migrate(cr, version):
    """Migrate existing appointments and check-in inspections to the updated workflow states."""
    if not version:
        return

    # 1. Migrate appointment states:
    #    draft / submitted / confirmed -> booked
    #    arrived -> reached
    #    no_show -> failed_to_reach
    cr.execute("""
        UPDATE automobile_service_appointment
           SET state = CASE state
               WHEN 'draft' THEN 'booked'
               WHEN 'submitted' THEN 'booked'
               WHEN 'confirmed' THEN 'booked'
               WHEN 'arrived' THEN 'reached'
               WHEN 'no_show' THEN 'failed_to_reach'
               ELSE state
           END
         WHERE state IN ('draft', 'submitted', 'confirmed', 'arrived', 'no_show')
    """)

    # 2. Migrate check-in inspection states: complete -> received
    cr.execute("""
        UPDATE automobile_service_inspection
           SET state = 'received'
         WHERE inspection_type = 'check_in'
           AND state = 'complete'
    """)
