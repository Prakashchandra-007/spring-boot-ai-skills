package com.acme.shop.payment;
@Component
public class PaymentGatewayClient {
    @Autowired private RestTemplate restTemplate;
    public PaymentResult charge(String token, BigDecimal amount) {
        return restTemplate.postForObject("https://api.razorpay.com/v1/payments", new ChargeRequest(token, amount), PaymentResult.class);
    }
    public void refund(String paymentId) {
        restTemplate.postForObject("https://api.razorpay.com/v1/refunds", paymentId, Void.class);
    }
    public List<GatewayTxn> dailyReport(LocalDate day) {
        return Arrays.asList(restTemplate.getForObject("https://api.razorpay.com/v1/reports?day=" + day, GatewayTxn[].class));
    }
}
