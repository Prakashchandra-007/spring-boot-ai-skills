package com.acme.shop.payment;
public interface PaymentRepository extends JpaRepository<Payment, Long> {
    Optional<Payment> findByGatewayId(String gatewayId);
    boolean existsByGatewayId(String gatewayId);
}
