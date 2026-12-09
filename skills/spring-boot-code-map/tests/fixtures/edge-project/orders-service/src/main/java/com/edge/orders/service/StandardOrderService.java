package com.edge.orders.service;

import com.edge.orders.domain.Order;
import com.edge.orders.domain.OrderLine;
import com.edge.orders.domain.OrderStatus;
import com.edge.orders.messaging.OrderPublisher;
import com.edge.orders.repository.OrderRepository;
import org.springframework.context.annotation.Primary;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.stream.Collectors;

/** Default order handling: saves orders and announces them. */
@Service
@Primary
public class StandardOrderService implements OrderService {

    private final OrderRepository orderRepository;
    private final OrderPublisher publisher;
    private final PricingService pricing;

    public StandardOrderService(OrderRepository orderRepository, OrderPublisher publisher, PricingService pricing) {
        this.orderRepository = orderRepository;
        this.publisher = publisher;
        this.pricing = pricing;
    }

    @Override
    public Order find(Long id) {
        return orderRepository.findById(id).orElseThrow(() -> new IllegalArgumentException("no order " + id));
    }

    @Override
    @Transactional
    public Order place(Long customerId, List<String> items) {
        List<OrderLine> lines = items.stream().map(OrderLine::of).collect(Collectors.toList());
        Order order = new Order(customerId, lines);
        order.setTotal(pricing.total(lines));
        order.setStatus(OrderStatus.NEW);
        Order saved = orderRepository.save(order);
        audit(saved);
        publisher.placed(saved);
        return saved;
    }

    @Override
    public List<Order> search(String query) {
        return orderRepository.findByCustomerNameContaining(query);
    }

    @Override
    public void cancel(Long id) {
        Order order = find(id);
        order.setStatus(OrderStatus.CANCELLED);
        orderRepository.save(order);
        this.audit(order);
    }

    @Transactional
    public void audit(Order order) {
        System.out.println("audit " + order);
    }
}
