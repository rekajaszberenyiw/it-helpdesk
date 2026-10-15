-- PostgreSQL schema for IT Helpdesk & Security Agent
-- Run this on the it_helpdesk database

-- LangGraph checkpoint tables (created by AsyncPostgresSaver.setup())
-- No manual tables needed — LangGraph creates them automatically.

-- ============================================================
-- Demo users for Streamlit UI login (not backend authorization)
-- ============================================================

CREATE TABLE IF NOT EXISTS roles (
    role_id SERIAL PRIMARY KEY,
    role_name VARCHAR(50) UNIQUE NOT NULL,  -- 'admin', 'user'
    description TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS users (
    user_id SERIAL PRIMARY KEY,
    username VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(256) NOT NULL,    -- demo credentials; use bcrypt in production
    full_name VARCHAR(200) DEFAULT '',
    role_id INTEGER REFERENCES roles(role_id) ON DELETE SET NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Seed default roles
INSERT INTO roles (role_name, description)
VALUES
    ('admin', 'IT Administrator — approval and RAG ingestion UI'),
    ('user', 'Employee — IT Helpdesk chat UI')
ON CONFLICT (role_name) DO NOTHING;

-- Seed default users (passwords are plain text for local demo only)
INSERT INTO users (username, password_hash, full_name, role_id, is_active)
VALUES
    ('admin', 'admin123', 'Admin User', (SELECT role_id FROM roles WHERE role_name = 'admin'), TRUE),
    ('employee', 'emp123', 'Employee', (SELECT role_id FROM roles WHERE role_name = 'user'), TRUE)
ON CONFLICT (username) DO NOTHING;

-- Persistent approval actions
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