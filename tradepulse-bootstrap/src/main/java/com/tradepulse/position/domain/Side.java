package com.tradepulse.position.domain;

/** 方向。 */
public enum Side {
    LONG,
    SHORT;

    public int sign() {
        return this == LONG ? 1 : -1;
    }
}
