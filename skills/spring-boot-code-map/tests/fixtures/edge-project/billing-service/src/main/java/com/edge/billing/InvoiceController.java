package com.edge.billing;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/invoices")
public class InvoiceController {

    private final InvoiceService invoices;

    public InvoiceController(InvoiceService invoices) {
        this.invoices = invoices;
    }

    @PostMapping("/{orderId}")
    public String create(@PathVariable Long orderId) {
        return invoices.create(orderId);
    }
}
