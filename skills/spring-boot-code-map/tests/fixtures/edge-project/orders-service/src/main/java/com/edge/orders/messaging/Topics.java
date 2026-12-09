package com.edge.orders.messaging;

public final class Topics {
    public static final String ORDER_PLACED = "${app.topics.orders}";
    public static final String AUDIT_EXCHANGE = "audit";

    private Topics() {
    }
}
