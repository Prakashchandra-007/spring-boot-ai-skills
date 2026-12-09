package com.edge.orders.domain;

import javax.persistence.Entity;
import javax.persistence.Id;
import java.math.BigDecimal;
import java.util.List;

@Entity
public class Order {
    @Id
    private Long id;
    private Long customerId;
    private List<OrderLine> lines;
    private BigDecimal total;
    private OrderStatus status;
    private boolean express;

    protected Order() {
    }

    public Order(Long customerId, List<OrderLine> lines) {
        this.customerId = customerId;
        this.lines = lines;
    }

    public Long getId() { return id; }
    public BigDecimal getTotal() { return total; }
    public void setTotal(BigDecimal total) { this.total = total; }
    public OrderStatus getStatus() { return status; }
    public void setStatus(OrderStatus status) { this.status = status; }
    public void markExpress() { this.express = true; }
}
