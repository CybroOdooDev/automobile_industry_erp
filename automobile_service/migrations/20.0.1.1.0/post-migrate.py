# -*- coding: utf-8 -*-


def migrate(cr, version):
    """Backfill newly added appointment_id and checkin_inspection_id columns after schema update."""
    if not version:
        return

    # 1. Backfill appointment_id on existing inspections from their linked job_card_id
    cr.execute("""
        UPDATE automobile_service_inspection insp
           SET appointment_id = jc.appointment_id
          FROM automobile_service_job_card jc
         WHERE insp.job_card_id = jc.id
           AND jc.appointment_id IS NOT NULL
           AND insp.appointment_id IS NULL
    """)

    # 2. Backfill checkin_inspection_id on existing appointments
    cr.execute("""
        UPDATE automobile_service_appointment appt
           SET checkin_inspection_id = sub.insp_id
          FROM (
              SELECT DISTINCT ON (appointment_id) appointment_id, id AS insp_id
                FROM automobile_service_inspection
               WHERE inspection_type = 'check_in'
                 AND appointment_id IS NOT NULL
               ORDER BY appointment_id, id DESC
          ) sub
         WHERE appt.id = sub.appointment_id
           AND appt.checkin_inspection_id IS NULL
    """)
