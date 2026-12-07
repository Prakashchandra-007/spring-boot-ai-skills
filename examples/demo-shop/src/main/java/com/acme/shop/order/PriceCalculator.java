package com.acme.shop.order;
public interface PriceCalculator { BigDecimal total(List<OrderItem> items); }
