package com.acme.shop.loyalty;
public interface LoyaltyAccountRepository extends JpaRepository<LoyaltyAccount, Long> { Optional<LoyaltyAccount> findByCustomerId(Long customerId); }
