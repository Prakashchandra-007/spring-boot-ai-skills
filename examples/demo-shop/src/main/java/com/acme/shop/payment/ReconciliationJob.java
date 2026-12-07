package com.acme.shop.payment;
@Component
@RequiredArgsConstructor
public class ReconciliationJob {
    private final PaymentService paymentService;
    @Scheduled(cron = "0 0 2 * * *")
    public void run() { paymentService.reconcile(LocalDate.now().minusDays(1)); }
}
