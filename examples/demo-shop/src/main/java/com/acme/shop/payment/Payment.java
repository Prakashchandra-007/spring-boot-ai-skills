package com.acme.shop.payment;
@Entity @Data
public class Payment { @Id private Long id; private Long customerId; private BigDecimal amount; private String gatewayId; private String status; private boolean refunded;
  public static Payment of(Long c, BigDecimal a, PaymentResult r){ Payment p = new Payment(); p.customerId=c; p.amount=a; return p; } }
