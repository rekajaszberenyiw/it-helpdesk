-- PostgreSQL schema for email-agent persistent state
-- Run this on the email_agent database

-- LangGraph checkpoint tables (created by AsyncPostgresSaver.setup())
-- No manual tables needed — LangGraph creates them automatically.

-- Approval queue persistent storage
CREATE TABLE IF NOT EXISTS approval_actions (
    key TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    thread_id TEXT NOT NULL DEFAULT '',
    action_type TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ,
    data JSONB NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_approval_actions_user_status ON approval_actions(user_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_approval_actions_thread_id ON approval_actions(thread_id, updated_at DESC);

-- Short-term conversation memory persistent storage
CREATE TABLE IF NOT EXISTS conversation_memory (
    entry_id BIGSERIAL PRIMARY KEY,
    session_id TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT 'default',
    thread_id TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'system',
    content TEXT NOT NULL DEFAULT '',
    metadata JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    data JSONB NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_conversation_memory_user_session ON conversation_memory(user_id, session_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_conversation_memory_thread_id ON conversation_memory(thread_id, created_at DESC);

-- Background task queue persistent storage
CREATE TABLE IF NOT EXISTS task_queue (
    key TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    thread_id TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    data JSONB NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_task_queue_user_status ON task_queue(user_id, status, updated_at DESC);

-- Human feedback learning storage
CREATE TABLE IF NOT EXISTS human_feedback (
    id BIGSERIAL PRIMARY KEY,
    action_id TEXT NOT NULL,
    decision VARCHAR(20) NOT NULL,
    feedback TEXT DEFAULT '',
    modifications JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_human_feedback_action ON human_feedback(action_id);
CREATE INDEX IF NOT EXISTS idx_human_feedback_created ON human_feedback(created_at);