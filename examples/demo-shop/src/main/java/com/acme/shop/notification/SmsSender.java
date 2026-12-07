package com.acme.shop.notification;
@Component
@Primary
public class SmsSender implements NotificationSender {
    @Autowired private RestTemplate restTemplate;
    @Override
    public void send(String to, String message) {
        restTemplate.postForObject("https://api.twilio.com/2010-04-01/Messages.json", new SmsRequest(to, message), Void.class);
    }
}
