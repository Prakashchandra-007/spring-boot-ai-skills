package com.edge.orders.service;

import com.edge.orders.domain.Order;
import org.springframework.stereotype.Service;

import java.util.Collections;
import java.util.List;

@Service("express")
public class ExpressOrderService implements OrderService {

    private final StandardOrderService delegate;

    public ExpressOrderService(StandardOrderService delegate) {
        this.delegate = delegate;
    }

    public Order find(Long id) {
        return delegate.find(id);
    }

    public Order place(Long customerId, List<String> items) {
        Order order = delegate.place(customerId, items);
        order.markExpress();
        return order;
    }

    public List<Order> search(String query) {
        return Collections.emptyList();
    }

    public void cancel(Long id) {
        delegate.cancel(id);
    }
}
