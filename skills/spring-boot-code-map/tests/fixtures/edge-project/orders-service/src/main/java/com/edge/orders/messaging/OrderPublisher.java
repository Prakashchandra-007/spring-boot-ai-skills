package com.edge.orders.messaging;

import com.edge.orders.domain.Order;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Component;

@Component
public class OrderPublisher {

    private final KafkaTemplate<String, Order> kafkaTemplate;
    private final ApplicationEventPublisher events;
    private final RabbitTemplate rabbitTemplate;

    @Value("${app.rabbit.queue}")
    private String auditQueue;

    public OrderPublisher(KafkaTemplate<String, Order> kafkaTemplate, ApplicationEventPublisher events,
                          RabbitTemplate rabbitTemplate) {
        this.kafkaTemplate = kafkaTemplate;
        this.events = events;
        this.rabbitTemplate = rabbitTemplate;
    }

    public void placed(Order order) {
        kafkaTemplate.send(Topics.ORDER_PLACED, String.valueOf(order.getId()), order);
        OrderPlacedEvent event = new OrderPlacedEvent(order);
        events.publishEvent(event);
        rabbitTemplate.convertAndSend(Topics.AUDIT_EXCHANGE, auditQueue, order);
    }
}
