package com.edge.orders.domain;

import java.math.BigDecimal;

/** One product on an order. */
public record OrderLine(String sku, int quantity, BigDecimal unitPrice) {
    public static OrderLine of(String sku) {
        return new OrderLine(sku, 1, BigDecimal.TEN);
    }
}
