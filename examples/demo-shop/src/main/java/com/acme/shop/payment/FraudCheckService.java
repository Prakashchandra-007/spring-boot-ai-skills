package com.acme.shop.payment;
@Service
@RequiredArgsConstructor
public class FraudCheckService {
    private final PaymentRepository paymentRepository;
    public void record(Long customerId, BigDecimal amount) {
        if (amount.compareTo(new BigDecimal("100000")) > 0) { flag(customerId); }
    }
    private void flag(Long customerId) { log.warn("Large payment by {}", customerId); }
}
