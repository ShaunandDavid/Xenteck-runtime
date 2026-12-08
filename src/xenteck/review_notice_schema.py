"""Shared schema for the closed synthetic review outbox."""

FIXTURE_REVIEW_NOTICE_SCHEMA = """
CREATE TABLE IF NOT EXISTS fixture_review_notice(
  workspace TEXT NOT NULL, channel TEXT NOT NULL CHECK(channel IN ('telegram','mcp-brain')),
  task_id TEXT NOT NULL, operation TEXT NOT NULL, revision INT NOT NULL, deadline DOUBLE PRECISION NOT NULL,
  delivered INT NOT NULL DEFAULT 0 CHECK(delivered IN (0,1)),
  PRIMARY KEY(workspace,channel,task_id,operation),
  FOREIGN KEY(task_id,operation) REFERENCES approval(task_id,operation));
"""
