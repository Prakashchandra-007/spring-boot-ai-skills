package com.acme.shop.order;
public interface OrderService {
    Order placeOrder(PlaceOrderRequest request);
    Order getOrder(Long id);
    void cancelOrder(Long id, String reason);
    int cancelUnpaidOrders();
}
