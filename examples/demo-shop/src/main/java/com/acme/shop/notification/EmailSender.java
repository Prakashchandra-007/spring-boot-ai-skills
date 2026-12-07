package com.acme.shop.notification;
@Component("emailSender")
@RequiredArgsConstructor
public class EmailSender implements NotificationSender {
    private final JavaMailSender mailSender;
    @Override
    public void send(String to, String message) {
        SimpleMailMessage m = new SimpleMailMessage(); m.setTo(to); m.setSubject(message);
        mailSender.send(m);
    }
}
