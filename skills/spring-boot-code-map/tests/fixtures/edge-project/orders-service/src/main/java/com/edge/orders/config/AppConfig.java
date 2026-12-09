package com.edge.orders.config;

import com.edge.orders.client.NotificationClient;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.client.RestTemplate;

@Configuration
public class AppConfig {

    @Bean
    public RestTemplate restTemplate() {
        return new RestTemplate();
    }

    @Bean(name = "notifier")
    public NotificationClient notificationClient(RestTemplate restTemplate) {
        return new NotificationClient(restTemplate, "http://notify");
    }
}
