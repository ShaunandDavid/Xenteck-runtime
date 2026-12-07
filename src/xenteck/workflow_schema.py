"""Portable durable workflow schema, installed before graph use."""

IDENTITY_INTAKE_PIN = "fixture-intake-v2"

WORKFLOW_SCHEMA = """
CREATE TABLE IF NOT EXISTS workflow(
  id TEXT PRIMARY KEY, root TEXT NOT NULL, max_parallel INTEGER NOT NULL, due DOUBLE PRECISION NOT NULL,
  cancelled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS workflow_node(
  workflow_id TEXT NOT NULL REFERENCES workflow(id), label TEXT NOT NULL,
  task_id TEXT UNIQUE NOT NULL REFERENCES task(id), status TEXT NOT NULL DEFAULT 'PENDING',
  output TEXT, lease TEXT, lease_until DOUBLE PRECISION, attempts INTEGER NOT NULL DEFAULT 0,
  seeded INTEGER NOT NULL DEFAULT 0, artifact TEXT, artifact_digest TEXT, failure TEXT,
  PRIMARY KEY(workflow_id, label));
CREATE TABLE IF NOT EXISTS workflow_edge(
  workflow_id TEXT NOT NULL, node TEXT NOT NULL, prerequisite TEXT NOT NULL,
  PRIMARY KEY(workflow_id,node,prerequisite),
  FOREIGN KEY(workflow_id,node) REFERENCES workflow_node(workflow_id,label),
  FOREIGN KEY(workflow_id,prerequisite) REFERENCES workflow_node(workflow_id,label));
"""

WORKFLOW_EXTENSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS workflow_extension(
  workflow_id TEXT PRIMARY KEY REFERENCES workflow(id),
  profile TEXT NOT NULL, revision INTEGER NOT NULL, sha256 TEXT NOT NULL);
"""
