-- Finished articles from before 2026-12-14 hold a finished question with no options;
-- give them the "Review with the agent" option (hitl.FINISHED_OPTIONS).
UPDATE articles
SET pending_interrupt = jsonb_set(
  pending_interrupt, '{options}', '[{"id": "agent_review", "label": "Review with the agent"}]'::jsonb
)
WHERE pending_interrupt->>'kind' = 'finished'
  AND pending_interrupt->'options' = '[]'::jsonb;
