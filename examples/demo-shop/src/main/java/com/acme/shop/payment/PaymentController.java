package com.acme.shop.payment;
@RestController
@RequestMapping("/api/payments")
@RequiredArgsConstructor
public class PaymentController {
    private final PaymentService paymentService;
    @PostMapping("/webhook")
    public void webhook(@RequestBody WebhookPayload payload) { paymentService.handleWebhook(payload); }
    @PostMapping("/{paymentId}/refund")
    @PreAuthorize("hasRole('ADMIN')")
    public void refund(@PathVariable String paymentId) { paymentService.refund(paymentId); }
}
