package com.acme.shop.order;
import com.acme.shop.common.KafkaTopics;
@Component
@RequiredArgsConstructor
public class OrderEventPublisher {
    private final KafkaTemplate<String, Object> kafkaTemplate;
    public void orderPlaced(Order order) {
        kafkaTemplate.send(KafkaTopics.ORDER_EVENTS, new OrderEvent("PLACED", order.getId(), order.getCustomerId()));
    }
    public void orderCancelled(Order order, String reason) {
        kafkaTemplate.send(KafkaTopics.ORDER_EVENTS, new OrderEvent("CANCELLED", order.getId(), order.getCustomerId()));
    }
}
