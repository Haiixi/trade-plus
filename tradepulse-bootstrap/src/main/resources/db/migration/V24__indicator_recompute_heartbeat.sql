ALTER TABLE indicator_recompute_jobs ADD COLUMN heartbeat_at TIMESTAMPTZ;

COMMENT ON COLUMN indicator_recompute_jobs.heartbeat_at IS 'Worker 心跳：认领与每个工作单元完成时刷新；RUNNING 超时未刷新视为孤儿，由下一次 enqueue 自动置 FAILED';

UPDATE indicator_recompute_jobs
SET heartbeat_at = started_at
WHERE heartbeat_at IS NULL AND started_at IS NOT NULL;
