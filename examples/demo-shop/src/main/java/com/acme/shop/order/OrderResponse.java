package com.acme.shop.order;
@Data @Builder
public class OrderResponse { private Long id; private String status;
  public static OrderResponse from(Order o){ return OrderResponse.builder().id(o.getId()).status(o.getStatus().name()).build(); } }
