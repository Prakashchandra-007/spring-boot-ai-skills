package com.edge.orders.client;

import org.springframework.cloud.openfeign.FeignClient;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;

@FeignClient(name = "billing-service")
public interface BillingClient {
    @PostMapping("/invoices/{orderId}")
    String createInvoice(@PathVariable("orderId") Long orderId);
}
