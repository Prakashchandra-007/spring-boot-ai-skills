package com.acme.shop.order;
@Entity
@Table(name = "orders")
@Data
public class Order {
    @Id @GeneratedValue private Long id;
    private Long customerId;
    private String paymentId;
    @Enumerated(EnumType.STRING) private OrderStatus status;
    @OneToMany(cascade = CascadeType.ALL) private List<OrderItem> items;
    private LocalDateTime createdAt;
}
