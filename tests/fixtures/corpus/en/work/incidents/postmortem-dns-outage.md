# Postmortem: partial DNS outage on 2025-08-21

## Summary

On 21 August 2025 part of our traffic could not reach the website for about 2 hours. The cause was a DNS record that was deleted by mistake while we were moving to a new DNS provider. No data was lost, but some users saw "site not found" until the record was restored.

## Timeline

- 09:30 The migration of our zone to the new provider starts, record by record.
- 10:05 The A record for the main site is removed from the old provider before the new one is checked.
- 10:12 Monitoring shows failing lookups from two regions.
- 10:40 The missing record is found and re-created on the new provider.
- 12:05 Most users are back. A few resolvers kept the old answer until their cache expired.

## Why recovery was slow

The record had a TTL of 24 hours. Resolvers that had cached the deleted answer kept using it, so some users stayed offline long after the fix. Changing the record helped only the users whose cache had already expired.

## What went well

- The monitoring alerted within seven minutes.
- The engineer on call knew where the zone export was stored.

## Lessons and actions

1. Lower the TTL to 300 seconds a few days before every DNS migration, and raise it again afterwards.
2. Require a two-person review for every DNS change, including deletions.
3. Compare the full list of records between the old and the new provider before switching anything.
4. Add a checklist for migrations to the operations wiki.
