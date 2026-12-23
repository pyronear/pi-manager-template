-- Keeps company."lastContactAt" up to date. Never moves the date backwards.
-- - a note linked to the company (or to one of its people) sets it to today, through a trigger;
-- - refresh_last_contact() takes the last synced email and the last past calendar event with one of its people.
--   It runs at the end of this file (backfill) and every hour from cron. Idempotent. Run with: psql -v schema=<workspace schema> -f this-file
-- Requires the custom company field "lastContactAt" (DATE).
SET search_path TO :"schema";

CREATE OR REPLACE FUNCTION bump_last_contact() RETURNS trigger AS $$
DECLARE cid uuid := NEW."targetCompanyId";
BEGIN
  IF cid IS NULL AND NEW."targetPersonId" IS NOT NULL THEN
    SELECT "companyId" INTO cid FROM person WHERE id = NEW."targetPersonId";
  END IF;
  IF cid IS NOT NULL THEN
    UPDATE company SET "lastContactAt" = CURRENT_DATE
    WHERE id = cid AND ("lastContactAt" IS NULL OR "lastContactAt" < CURRENT_DATE);
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql SET search_path FROM CURRENT;  -- Twenty's connection uses another search_path

DROP TRIGGER IF EXISTS note_target_bump_last_contact ON "noteTarget";
CREATE TRIGGER note_target_bump_last_contact AFTER INSERT ON "noteTarget"
  FOR EACH ROW EXECUTE FUNCTION bump_last_contact();

CREATE OR REPLACE FUNCTION refresh_last_contact() RETURNS integer AS $$
  WITH contact AS (
    SELECT p."companyId" AS cid, max(m."receivedAt")::date AS d
      FROM "messageParticipant" mp
      JOIN message m ON m.id = mp."messageId" AND m."deletedAt" IS NULL
                    AND m."messageCampaignId" IS NULL AND NOT coalesce(m."isDraft", false)  -- our own mass mailings are not contact
      JOIN person p ON p.id = mp."personId" AND p."deletedAt" IS NULL
     WHERE p."companyId" IS NOT NULL AND m."receivedAt" <= now()
     GROUP BY 1
    UNION ALL
    SELECT p."companyId", max(e."startsAt")::date
      FROM "calendarEventParticipant" ep
      JOIN "calendarEvent" e ON e.id = ep."calendarEventId" AND e."deletedAt" IS NULL AND NOT coalesce(e."isCanceled", false)
      JOIN person p ON p.id = ep."personId" AND p."deletedAt" IS NULL
     WHERE p."companyId" IS NOT NULL AND e."startsAt" <= now()
     GROUP BY 1
  ), latest AS (SELECT cid, max(d) AS d FROM contact GROUP BY 1),
  bumped AS (
    UPDATE company c SET "lastContactAt" = l.d FROM latest l
     WHERE c.id = l.cid AND (c."lastContactAt" IS NULL OR c."lastContactAt" < l.d)
    RETURNING 1
  )
  SELECT count(*)::integer FROM bumped;
$$ LANGUAGE sql SET search_path FROM CURRENT;

SELECT refresh_last_contact() AS companies_bumped;
