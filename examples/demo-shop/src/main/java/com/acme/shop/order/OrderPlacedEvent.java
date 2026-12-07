package com.acme.shop.order;
public record OrderPlacedEvent(Long orderId, Long customerId, BigDecimal total) {}
