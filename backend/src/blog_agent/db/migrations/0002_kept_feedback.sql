-- The last real validator feedback, kept after the article finishes.
ALTER TABLE articles ADD COLUMN kept_feedback_md text NOT NULL DEFAULT '';
