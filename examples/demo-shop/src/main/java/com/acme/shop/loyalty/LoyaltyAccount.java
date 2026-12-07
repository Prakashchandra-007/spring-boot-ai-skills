package com.acme.shop.loyalty;
@Entity @Data
public class LoyaltyAccount { @Id private Long id; private Long customerId; private int points; public LoyaltyAccount(Long c){ customerId = c; } }
