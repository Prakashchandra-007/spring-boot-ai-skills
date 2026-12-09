package com.edge.orders.service;

import com.edge.orders.domain.Order;
import java.util.List;

/** Business operations on orders. */
public interface OrderService {
    Order find(Long id);

    Order place(Long customerId, List<String> items);

    List<Order> search(String query);

    void cancel(Long id);

    default String describe() {
        return "orders";
    }
}
