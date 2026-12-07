package com.acme.shop.order;
@Component
public class OrderValidator {
    public void validate(PlaceOrderRequest request) {
        if (request.getItems() == null || request.getItems().isEmpty()) {
            throw new IllegalArgumentException("Cart is empty");
        }
        request.getItems().forEach(i -> { if (i.getQuantity() < 1 || i.getQuantity() > 50) throw new IllegalArgumentException("Bad quantity"); });
    }
}
