package com.acme.shop.inventory;
@Repository
public interface StockRepository extends JpaRepository<Stock, Long> { Optional<Stock> findBySku(String sku); }
