"""Shared additive schema for durable synthetic schedules."""

RECURRENCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS recurring_fixture_v1(
    id TEXT PRIMARY KEY, scope TEXT NOT NULL,
    starts BIGINT NOT NULL, stops BIGINT NOT NULL, "interval" BIGINT NOT NULL,
    next_due BIGINT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
    task_id TEXT REFERENCES task(id), job_id TEXT REFERENCES job(id),
    slot BIGINT
)
"""
