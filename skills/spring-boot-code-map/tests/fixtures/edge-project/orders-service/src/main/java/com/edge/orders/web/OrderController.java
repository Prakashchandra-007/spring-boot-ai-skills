package com.edge.orders.web;

import com.edge.orders.service.OrderService;
import com.edge.orders.domain.Order;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.web.bind.annotation.*;

import java.util.List;

/**
 * REST API for orders. Supports <b>create</b>, lookup and {@code search}.
 * @author someone
 */
@RestController
@RequestMapping("/orders")
public class OrderController {

    private final OrderService orderService;
    @Qualifier("express")
    private final OrderService expressOrders;

    public OrderController(OrderService orderService, @Qualifier("express") OrderService expressOrders) {
        this.orderService = orderService;
        this.expressOrders = expressOrders;
    }

    /** Returns one order. */
    @GetMapping("/{id}")
    public Order get(@PathVariable("id") Long id) {
        return orderService.find(id);
    }

    @PostMapping
    public Order create(@RequestBody CreateRequest request) {
        Order order = orderService.place(request.customerId(), request.items());
        return order;
    }

    @PostMapping(path = "/express")
    public Order createExpress(@RequestBody CreateRequest request) {
        return expressOrders.place(request.customerId(), request.items());
    }

    @RequestMapping(value = "/search", method = RequestMethod.POST)
    public List<Order> search(@RequestParam(name = "q", required = false) String query, final int... pages) {
        // a comment with a call(inside) and a { brace
        String note = "not a call() { here }";
        char quote = '"';
        return orderService.search(query == null ? "" : query.trim());
    }

    @DeleteMapping("/{id}")
    public void cancel(@PathVariable Long id) {
        orderService.cancel(id);
    }

    /** Request body for creating an order. */
    public record CreateRequest(Long customerId, List<String> items) {
    }
}
