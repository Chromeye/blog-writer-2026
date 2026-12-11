-- The last real validator feedback, kept after the article finishes.
ALTER TABLE articles ADD COLUMN kept_feedback_md text NOT NULL DEFAULT '';
-- Articles from before this column: last_feedback_md is only non-empty when the validator
-- stopped at the feedback limit, and then it is the last real feedback.
UPDATE articles SET kept_feedback_md = last_feedback_md WHERE last_feedback_md <> '';
