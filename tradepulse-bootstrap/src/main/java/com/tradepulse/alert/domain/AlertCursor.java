package com.tradepulse.alert.domain;

import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 事件源游标：记录已消费到的最大 id，供轮询器增量扫描。 */
@Entity
@Table(name = "alert_cursors")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class AlertCursor {

    @Id
    @Column(length = 64)
    private String name;

    @Column(name = "last_id", nullable = false)
    private long lastId;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static AlertCursor of(String name) {
        AlertCursor cursor = new AlertCursor();
        cursor.name = name;
        cursor.lastId = 0;
        cursor.updatedAt = Instant.now();
        return cursor;
    }

    public void advance(long id) {
        this.lastId = Math.max(this.lastId, id);
        this.updatedAt = Instant.now();
    }
}
