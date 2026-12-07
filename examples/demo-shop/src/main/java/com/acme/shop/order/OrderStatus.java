package com.acme.shop.order;
public enum OrderStatus { PENDING_PAYMENT, PAID("x"), CANCELLED { public String label(){ return "c"; } }; OrderStatus(){} OrderStatus(String s){} public String label(){ return name(); } }
