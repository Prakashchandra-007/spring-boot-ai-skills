package com.acme.shop.customer;
@Entity @Data public class Customer { @Id private Long id; private String name; private String email; private String paymentToken; public Customer(String n, String e){ name=n; email=e; } }
