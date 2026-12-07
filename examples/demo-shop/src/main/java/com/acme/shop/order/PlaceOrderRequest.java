package com.acme.shop.order;
@Data
public class PlaceOrderRequest { @NotNull private Long customerId; private List<OrderItem> items; }
