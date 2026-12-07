package com.acme.shop.notification;
import com.acme.shop.customer.CustomerService;
@Service
@RequiredArgsConstructor
public class NotificationService {
    private final CustomerService customerService;
    private final JavaMailSender mailSender;
    public void sendOrderConfirmation(Long customerId, Long orderId) {
        Customer c = customerService.getCustomer(customerId);
        mailSender.send(buildMail(c.getEmail(), "Order " + orderId + " confirmed"));
    }
    public void sendCancellation(Long customerId, Long orderId) {
        Customer c = customerService.getCustomer(customerId);
        mailSender.send(buildMail(c.getEmail(), "Order " + orderId + " cancelled"));
    }
    private SimpleMailMessage buildMail(String to, String subject) {
        SimpleMailMessage m = new SimpleMailMessage(); m.setTo(to); m.setSubject(subject); return m;
    }
}
