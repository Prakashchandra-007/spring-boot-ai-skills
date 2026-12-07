package com.acme.shop.notification;
import com.acme.shop.customer.CustomerService;
@Service
@RequiredArgsConstructor
public class NotificationService {
    private final CustomerService customerService;
    @Autowired @Qualifier("emailSender") private NotificationSender emailChannel;
    @Autowired private NotificationSender smsChannel;
    public void sendOrderConfirmation(Long customerId, Long orderId) {
        Customer c = customerService.getCustomer(customerId);
        emailChannel.send(c.getEmail(), "Order " + orderId + " confirmed");
    }
    public void sendCancellation(Long customerId, Long orderId) {
        Customer c = customerService.getCustomer(customerId);
        smsChannel.send(c.getPhone(), "Order " + orderId + " cancelled");
    }
}
