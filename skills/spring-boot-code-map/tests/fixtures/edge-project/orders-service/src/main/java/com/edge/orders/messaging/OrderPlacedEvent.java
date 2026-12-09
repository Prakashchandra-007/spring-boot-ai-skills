package com.edge.orders.messaging;

import com.edge.orders.domain.Order;

public class OrderPlacedEvent extends BaseEvent {
    private final Order order;

    public OrderPlacedEvent(Order order) {
        this.order = order;
    }

    public Order getOrder() {
        return order;
    }
}
