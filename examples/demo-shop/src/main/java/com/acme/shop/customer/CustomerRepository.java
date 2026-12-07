package com.acme.shop.customer;
public interface CustomerRepository extends JpaRepository<Customer, Long> { boolean existsByEmail(String email); }
