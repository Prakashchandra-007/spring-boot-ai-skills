package com.acme.shop.inventory;
@Entity @Data public class Stock { @Id private Long id; private String sku; private int available; public Stock(String sku){ this.sku = sku; } }
