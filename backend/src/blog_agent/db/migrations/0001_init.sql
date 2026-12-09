CREATE TABLE articles (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  title text NOT NULL, topic text NOT NULL, company text NOT NULL,
  author text NOT NULL DEFAULT '',
  status text NOT NULL CHECK (status IN ('queued','researching','needs_input','writing',
         'validating','completed','editing','failed','cancelled')),
  stage smallint NOT NULL DEFAULT 1, research_round smallint NOT NULL DEFAULT 1,
  pending_interrupt jsonb, failed_stage smallint, error text,
  progress_note text NOT NULL DEFAULT '',
  plan_md text NOT NULL DEFAULT '', article_md text NOT NULL DEFAULT '',
  last_feedback_md text NOT NULL DEFAULT '', word_count integer NOT NULL DEFAULT 0,
  sources jsonb NOT NULL DEFAULT '[]', edit_round smallint NOT NULL DEFAULT 0,
  thinking_model text NOT NULL, fast_model text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz
);
CREATE INDEX articles_created_at ON articles (created_at DESC);
CREATE TABLE chat_messages (
  id bigserial PRIMARY KEY,
  article_id uuid NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  role text NOT NULL CHECK (role IN ('agent','user','system')),
  author text, text text NOT NULL, options jsonb, chosen_option text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX chat_messages_article ON chat_messages (article_id, id);
CREATE TABLE settings (
  id smallint PRIMARY KEY CHECK (id = 1), data jsonb NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE llm_calls (
  id bigserial PRIMARY KEY,
  article_id uuid REFERENCES articles(id) ON DELETE SET NULL,
  role text NOT NULL, model_id text NOT NULL,
  input_tokens integer NOT NULL, output_tokens integer NOT NULL,
  cost_usd numeric(12,6) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX llm_calls_article ON llm_calls (article_id);
CREATE INDEX llm_calls_created_at ON llm_calls (created_at);
