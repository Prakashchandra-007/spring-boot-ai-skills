package com.acme.shop.inventory;
@FeignClient(name = "warehouse", url = "${warehouse.url}")
public interface WarehouseClient {
    @GetMapping("/stock")
    List<WarehouseStock> allStock();
}
