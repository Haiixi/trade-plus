package com.tradepulse.position.domain;

import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** position 包定时任务游标：记录已消费的最大源 id，供轮询器增量扫描（不复用 alert 包游标）。 */
@Entity
@Table(name = "execution_task_cursors")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class ExecutionTaskCursor {

    @Id
    @Column(length = 64)
    private String name;

    @Column(name = "last_id", nullable = false)
    private long lastId;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    /** 新游标：last_id 由调用方显式初始化（信号游标初始化为当前最大信号 id，不回放历史）。 */
    public static ExecutionTaskCursor of(String name, long lastId) {
        ExecutionTaskCursor cursor = new ExecutionTaskCursor();
        cursor.name = name;
        cursor.lastId = lastId;
        cursor.updatedAt = Instant.now();
        return cursor;
    }

    public void advance(long id) {
        this.lastId = Math.max(this.lastId, id);
        this.updatedAt = Instant.now();
    }
}
