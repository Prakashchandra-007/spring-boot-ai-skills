package com.acme.shop.order;
public interface OrderRepository extends JpaRepository<Order, Long> {
    List<Order> findByStatusAndCreatedAtBefore(OrderStatus status, LocalDateTime before);
    List<Order> findByCustomerIdOrderByCreatedAtDesc(Long customerId);
}
