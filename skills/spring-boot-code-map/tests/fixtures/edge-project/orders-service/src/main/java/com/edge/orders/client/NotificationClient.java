package com.edge.orders.client;

import org.springframework.web.client.RestTemplate;

public class NotificationClient {
    private final RestTemplate restTemplate;
    private final String baseUrl;

    public NotificationClient(RestTemplate restTemplate, String baseUrl) {
        this.restTemplate = restTemplate;
        this.baseUrl = baseUrl;
    }

    public void notify(String message) {
        restTemplate.postForObject(baseUrl + "/notify", message, String.class);
    }
}
