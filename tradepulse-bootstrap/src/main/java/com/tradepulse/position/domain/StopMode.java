package com.tradepulse.position.domain;

/** 止损方式：直接给价、按结构区域推导、接针带止损、接针不带止损。 */
public enum StopMode {
    PRICE,
    ZONE,
    WITH_STOP,
    NO_STOP;

    public boolean isZoneBased() {
        return this == ZONE;
    }

    public boolean isPullback() {
        return this == WITH_STOP || this == NO_STOP;
    }
}
