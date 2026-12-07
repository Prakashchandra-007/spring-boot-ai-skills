package com.acme.shop.order;
public record OrderEvent(String type, Long orderId, Long customerId) {}
