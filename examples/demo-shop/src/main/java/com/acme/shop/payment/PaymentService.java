package com.acme.shop.payment;
import com.acme.shop.customer.Customer;
import com.acme.shop.common.Audited;
@Service
@RequiredArgsConstructor
public class PaymentService {
    private final PaymentGatewayClient gatewayClient;
    private final PaymentRepository paymentRepository;
    private final FraudCheckService fraudCheckService;

    public PaymentResult charge(Customer customer, BigDecimal amount) {
        PaymentResult result = gatewayClient.charge(customer.getPaymentToken(), amount);
        paymentRepository.save(Payment.of(customer.getId(), amount, result));
        fraudCheckService.record(customer.getId(), amount);
        return result;
    }

    @Audited(action = "REFUND")
    public void refund(String paymentId) {
        gatewayClient.refund(paymentId);
        paymentRepository.findByGatewayId(paymentId).ifPresent(p -> { p.setRefunded(true); paymentRepository.save(p); });
    }

    public void reconcile(LocalDate day) {
        List<GatewayTxn> report = gatewayClient.dailyReport(day);
        for (GatewayTxn t : report) {
            if (!paymentRepository.existsByGatewayId(t.getId())) {
                log.warn("Missing payment {}", t.getId());
            }
        }
    }

    public void handleWebhook(WebhookPayload payload) {
        paymentRepository.findByGatewayId(payload.getPaymentId()).ifPresent(p -> { p.setStatus(payload.getStatus()); paymentRepository.save(p); });
    }
}
