package com.acme.shop.notification;
import com.acme.shop.order.OrderEvent;
@Component
@RequiredArgsConstructor
public class OrderEventListener {
    private final NotificationService notificationService;
    @KafkaListener(topics = "${app.kafka.order-topic}", groupId = "notifications")
    public void onOrderEvent(OrderEvent event) {
        switch (event.type()) {
            case "PLACED": notificationService.sendOrderConfirmation(event.customerId(), event.orderId()); break;
            case "CANCELLED": notificationService.sendCancellation(event.customerId(), event.orderId()); break;
            default: break;
        }
    }
}
