package com.acme.shop.order;
@Component
@RequiredArgsConstructor
public class OrderEventPublisher {
    private final KafkaTemplate<String, Object> kafkaTemplate;
    public void orderPlaced(Order order) {
        kafkaTemplate.send("order-events", new OrderEvent("PLACED", order.getId(), order.getCustomerId()));
    }
    public void orderCancelled(Order order, String reason) {
        kafkaTemplate.send("order-events", new OrderEvent("CANCELLED", order.getId(), order.getCustomerId()));
    }
}
