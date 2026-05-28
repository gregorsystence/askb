-- Idempotent seed/update for main mandant and contact.
-- Requested data:
--   Firma: ASKB Anlagenservice
--   Kontakt: Kai Bischoff
--   Adresse: Heidestrasse 24a, 06901 Kemberg, Deutschland

WITH existing AS (
    SELECT id
    FROM mandants
    WHERE deleted_at IS NULL
      AND (
        company_name_normalized = 'askb_anlagenservice'
        OR lower(company_name) = lower('ASKB Anlagenservice')
      )
    ORDER BY updated_at DESC
    LIMIT 1
),
updated AS (
    UPDATE mandants m
    SET company_name = 'ASKB Anlagenservice',
        company_name_normalized = 'askb_anlagenservice',
        street = 'Heidestrasse',
        house_number = '24a',
        postal_code = '06901',
        city = 'Kemberg',
        country = 'Deutschland',
        status = 'active',
        notes = COALESCE(NULLIF(m.notes, ''), 'seed_main_mandant_sql'),
        owner_first_name = COALESCE(m.owner_first_name, 'Kai'),
        owner_last_name = COALESCE(m.owner_last_name, 'Bischoff'),
        updated_at = now()
    WHERE m.id IN (SELECT id FROM existing)
    RETURNING m.id
),
inserted AS (
    INSERT INTO mandants (
        company_name,
        company_name_normalized,
        street,
        house_number,
        postal_code,
        city,
        country,
        status,
        notes,
        owner_first_name,
        owner_last_name
    )
    SELECT
        'ASKB Anlagenservice',
        'askb_anlagenservice',
        'Heidestrasse',
        '24a',
        '06901',
        'Kemberg',
        'Deutschland',
        'active',
        'seed_main_mandant_sql',
        'Kai',
        'Bischoff'
    WHERE NOT EXISTS (SELECT 1 FROM existing)
    RETURNING id
),
target AS (
    SELECT id FROM updated
    UNION ALL
    SELECT id FROM inserted
)
INSERT INTO mandant_contacts (
    mandant_id,
    first_name,
    last_name,
    email,
    phone,
    position,
    notes,
    active
)
SELECT
    t.id,
    'Kai',
    'Bischoff',
    NULL,
    NULL,
    'Ansprechpartner',
    'seed_main_mandant_sql',
    TRUE
FROM target t
WHERE NOT EXISTS (
    SELECT 1
    FROM mandant_contacts mc
    WHERE mc.deleted_at IS NULL
      AND mc.mandant_id = t.id
      AND lower(coalesce(mc.first_name, '')) = 'kai'
      AND lower(mc.last_name) = 'bischoff'
);
