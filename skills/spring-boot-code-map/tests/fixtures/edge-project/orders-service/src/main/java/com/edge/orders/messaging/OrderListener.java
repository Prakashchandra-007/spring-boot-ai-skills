package com.edge.orders.messaging;

import com.edge.orders.domain.Order;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.context.event.EventListener;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

@Component
public class OrderListener {

    @KafkaListener(topics = Topics.ORDER_PLACED, groupId = "orders")
    public void onKafka(Order order) {
        log(order);
    }

    @EventListener
    public void onPlaced(OrderPlacedEvent event) {
        log(event.getOrder());
    }

    @EventListener(BaseEvent.class)
    public void onAnyEvent() {
    }

    @RabbitListener(queues = "${app.rabbit.queue}")
    public void onAudit(Order order) {
        log(order);
    }

    private void log(Order order) {
    }
}
