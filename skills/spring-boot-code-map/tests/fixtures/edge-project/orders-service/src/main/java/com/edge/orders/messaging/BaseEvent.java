package com.edge.orders.messaging;

public abstract class BaseEvent {
    private final long createdAt = System.currentTimeMillis();
}
